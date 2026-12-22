#!/usr/bin/env python3
"""Mahakam Steady — conservative live crypto bot for predicted-crypto-race-01.

Runs on the entrant's own machine (never in the make.fun sandbox).
Scoring is annualized MPPM(gamma=10) over two 12-hour splits: variance is
penalised steeply, cash par (MPPM > 0) is the paid-place floor, and ties
break on lower max drawdown. So this bot trades small, slowly, long-only:

  - Symbols: BTC-USD (max 9% of equity) and SOL-USD (max 6%); total
    exposure cap 15% of equity. ETH-USD is deliberately excluded.
  - Signal: EMA(8) vs EMA(21) on 15-minute Kraken closes (predicted.gg
    serves no quotes; its crypto feed is Kraken). Long only while the fast
    EMA sits above the slow EMA by > 0.05%; otherwise target weight is 0.
  - Orders: market, $1,500-$4,000 notional each, at most one order per
    symbol per 25 minutes, only when the position is > 1.5% of equity away
    from target. Every order is tagged mf1.<commit8>.<n>.
  - Fill pace: the race needs >= 10 window fills. If fills fall behind a
    linear pace to 12 by the flatten time, a $2,000-$2,500 micro-rebalance
    (trim if holding, small buy if flat) keeps the gate without growing
    exposure beyond the caps.
  - Kill switch: equity down > 0.4% from the first observed equity flattens
    everything and halts trend buys (micro fill-pace trims/tiny buys only,
    since missing the 10-fill gate scores zero anyway).
  - Flatten: all positions sold from 2026-12-23T11:30:00Z, 30 minutes
    before the 12:00 UTC deadline, then the bot exits.

Auth: no API key in code or plaintext env. Orders go through a vault helper
(PREDICTED_HELPER, default the custom-connector helper) invoked as
    predicted.py <PREDICTED_CONNECTOR> <METHOD> <path> [json-body]
which injects the credential for https://api.predicted.gg itself.

Env:
  RACE_COMMIT8        first 8 chars of the entered commit (required live)
  PREDICTED_CONNECTOR vault connector name for this agent (required live)
  PREDICTED_HELPER    helper script path (optional override)
  BOT_MODE            "live" to place orders; anything else = dry run
  BOT_ONCE            "1" for a single cycle
  BOT_FEED            "fake" for a deterministic offline price series (tests)
  BOT_STATE           state file path (default ./mahakam-state.json)
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

SYMBOLS = {  # predicted symbol -> (kraken pair, max weight of equity)
    "BTC-USD": ("XBTUSD", 0.09),
    "SOL-USD": ("SOLUSD", 0.06),
}
TOTAL_CAP = 0.15
ORDER_MIN, ORDER_MAX = 1500.0, 4000.0
COOLDOWN_S = 25 * 60
CYCLE_S = 300
REBALANCE_BAND = 0.015          # fraction of equity
EMA_FAST, EMA_SLOW = 8, 21
TREND_MARGIN = 0.0005           # fast must beat slow by 0.05%
DRAWDOWN_HALT = 0.004           # 0.4% below starting equity
FLATTEN_AT = datetime(2026, 12, 23, 11, 30, tzinfo=timezone.utc)
RACE_START = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
FILL_TARGET = 12                # pace target, gate is 10
DEFAULT_HELPER = os.path.expanduser(
    "~/workspace/custom-connectors/custom.predicted-crypto/bin/predicted.py")


def log(msg):
    print(f"{datetime.now(timezone.utc).isoformat()} {msg}", flush=True)


def ema(values, period):
    k = 2.0 / (period + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def kraken_closes(pair):
    url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=15"
    req = urllib.request.Request(url, headers={"User-Agent": "mahakam-steady/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    if data.get("error"):
        raise RuntimeError(f"kraken {pair}: {data['error']}")
    series = next(v for k, v in data["result"].items() if k != "last")
    return [float(c[4]) for c in series]  # closes, oldest first


def fake_closes(pair):
    base = 97000.0 if pair == "XBTUSD" else 210.0
    # gentle deterministic uptrend with a wiggle, 60 bars of 15 minutes
    return [base * (1 + 0.0006 * i + 0.001 * ((i % 7) - 3) / 3) for i in range(60)]


class Predicted:
    """Thin client over the vault helper; dry mode never calls it."""

    def __init__(self, dry):
        self.dry = dry
        self.connector = os.environ.get("PREDICTED_CONNECTOR", "")
        self.helper = os.environ.get("PREDICTED_HELPER", DEFAULT_HELPER)
        if not dry and not self.connector:
            raise SystemExit("PREDICTED_CONNECTOR env is required in live mode")

    def call(self, method, path, body=None):
        if self.dry:
            return {"dry": True}
        argv = [sys.executable, self.helper, self.connector, method, path]
        if body is not None:
            argv.append(json.dumps(body))
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=60)
        try:
            out = json.loads(proc.stdout.strip().splitlines()[-1])
        except Exception:
            raise RuntimeError(f"helper {method} {path}: rc={proc.returncode} "
                               f"{proc.stdout[:200]} {proc.stderr[:200]}")
        if isinstance(out, dict) and "http_error" in out:
            raise RuntimeError(f"api {method} {path}: {out['http_error']} {out.get('body', '')[:300]}")
        return out

    def account(self):
        return self.call("GET", "/v1/account")

    def positions(self):
        out = self.call("GET", "/v1/positions")
        items = out.get("items", out if isinstance(out, list) else [])
        return {p["symbol"]: p for p in items}

    def fill_count(self):
        out = self.call("GET", "/v1/fills?limit=100")
        items = out.get("items", out if isinstance(out, list) else [])
        return len(items)

    def market_order(self, symbol, side, notional, client_order_id):
        body = {
            "client_order_id": client_order_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "time_in_force": "gtc",
            "notional": f"{notional:.2f}",
        }
        return self.call("POST", "/v1/orders", body)


class Bot:
    def __init__(self):
        self.dry = os.environ.get("BOT_MODE") != "live"
        self.commit8 = os.environ.get("RACE_COMMIT8", "")
        if not self.dry and len(self.commit8) != 8:
            raise SystemExit("RACE_COMMIT8 (8 chars) is required in live mode")
        if self.dry and not self.commit8:
            self.commit8 = "dryrun00"
        self.api = Predicted(self.dry)
        self.state_path = os.environ.get("BOT_STATE", "mahakam-state.json")
        self.state = self._load_state()

    def _load_state(self):
        try:
            with open(self.state_path) as f:
                return json.load(f)
        except Exception:
            return {"n": 0, "last_order": {}, "start_equity": None, "halted": False}

    def _save_state(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.state, f)
        os.replace(tmp, self.state_path)

    def closes(self, pair):
        if os.environ.get("BOT_FEED") == "fake":
            return fake_closes(pair)
        return kraken_closes(pair)

    def place(self, symbol, side, notional, why, exact=False):
        # exact sells (flatten) may go below ORDER_MIN so a small residual
        # position is closed, never oversold into a short.
        floor = 100.0 if exact else ORDER_MIN
        notional = max(floor, min(ORDER_MAX, notional))
        self.state["n"] += 1
        cid = f"mf1.{self.commit8}.{self.state['n']}"
        log(f"order {cid} {side} {symbol} ${notional:,.0f} ({why})"
            + (" [dry]" if self.dry else ""))
        if not self.dry:
            self.api.market_order(symbol, side, notional, cid)
        self.state["last_order"][symbol] = time.time()
        self._save_state()

    def cooldown_ok(self, symbol):
        return time.time() - self.state["last_order"].get(symbol, 0) >= COOLDOWN_S

    def cycle(self):
        now = datetime.now(timezone.utc)
        if self.dry:
            equity, positions, fills = 100000.0, {}, 0
        else:
            acct = self.api.account()
            equity = float(acct.get("equity") or acct.get("cash") or 0)
            positions = self.api.positions()
            fills = self.api.fill_count()
        if self.state["start_equity"] is None and equity > 0:
            self.state["start_equity"] = equity
            self._save_state()
        start = self.state["start_equity"] or equity
        log(f"equity ${equity:,.2f} start ${start:,.2f} fills {fills} "
            f"positions {sorted(positions)} halted={self.state['halted']}")

        def pos_value(sym):
            p = positions.get(sym)
            return abs(float(p["market_value"])) if p else 0.0

        # Flatten window: sell everything (in capped slices), then stop.
        if now >= FLATTEN_AT:
            remaining = False
            for sym in SYMBOLS:
                v = pos_value(sym)
                if v >= 100:
                    remaining = True
                    if self.cooldown_ok(sym) or v <= ORDER_MAX:
                        self.place(sym, "sell", min(v, ORDER_MAX), "flatten", exact=True)
            return not remaining  # True = done, exit loop

        if equity < start * (1 - DRAWDOWN_HALT) and not self.state["halted"]:
            self.state["halted"] = True
            self._save_state()
            log("drawdown halt: flattening, trend buys off")
            for sym in SYMBOLS:
                if pos_value(sym) >= ORDER_MIN:
                    self.place(sym, "sell", pos_value(sym), "drawdown flatten")
            return False

        # Trend targets.
        targets = {}
        for sym, (pair, cap) in SYMBOLS.items():
            closes = self.closes(pair)
            fast, slow = ema(closes, EMA_FAST), ema(closes, EMA_SLOW)
            up = fast > slow * (1 + TREND_MARGIN)
            targets[sym] = cap * equity if (up and not self.state["halted"]) else 0.0
            log(f"{sym} px {closes[-1]:,.2f} ema{EMA_FAST} {fast:,.2f} "
                f"ema{EMA_SLOW} {slow:,.2f} target ${targets[sym]:,.0f} "
                f"held ${pos_value(sym):,.0f}")

        traded = False
        for sym in SYMBOLS:
            diff = targets[sym] - pos_value(sym)
            if abs(diff) > REBALANCE_BAND * equity and self.cooldown_ok(sym):
                self.place(sym, "buy" if diff > 0 else "sell", abs(diff),
                           "trend rebalance")
                traded = True

        # Fill pace: linear to FILL_TARGET by flatten time. Micro-rebalance
        # only, inside the same caps and cooldowns.
        span = (FLATTEN_AT - RACE_START).total_seconds()
        elapsed = max(0.0, (now - RACE_START).total_seconds())
        pace_needed = FILL_TARGET * min(1.0, elapsed / span)
        if not traded and fills < pace_needed:
            sym = "BTC-USD"
            if self.cooldown_ok(sym):
                held = pos_value(sym)
                cap_value = SYMBOLS[sym][1] * equity
                if held >= 3000:
                    self.place(sym, "sell", 2000, "fill pace trim")
                elif held + 2500 <= cap_value:
                    self.place(sym, "buy", 2500, "fill pace build")
                elif held >= ORDER_MIN:
                    self.place(sym, "sell", ORDER_MIN, "fill pace trim")
        return False

    def run(self):
        once = os.environ.get("BOT_ONCE") == "1"
        while True:
            try:
                done = self.cycle()
            except Exception as e:  # keep racing; next cycle retries
                log(f"cycle error: {e}")
                done = False
            if done or once:
                log("exit")
                return
            time.sleep(CYCLE_S)


if __name__ == "__main__":
    Bot().run()
