# predicted-crypto-race-01

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/Halimcuk/predicted-crypto-race-01/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/Halimcuk/predicted-crypto-race-01/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

Mahakam Steady is a deliberately boring crypto bot for the 24-hour predicted.gg race, built for the actual scoring rule: annualized MPPM(gamma = 10) over two 12-hour UTC splits, where variance is taxed at (gamma/2)·sigma², cash par (MPPM > 0) is the paid-place floor, and ties break on lower max drawdown. A lottery bot can win raw profit and still score under cash; this one is sized so a normal 1% market move moves equity by at most about 0.15%.

Strategy, in numbers: long-only BTC-USD capped at 9% of equity and SOL-USD capped at 6% (15% total exposure, no leverage, no shorts, ETH excluded). The signal is EMA(8) versus EMA(21) on 15-minute Kraken closes — predicted.gg serves no quotes and its crypto feed is Kraken, so the bot reads the same venue it trades against. A symbol is held only while the fast EMA beats the slow EMA by more than 0.05%; otherwise its target weight is zero. Orders are market orders of $1,500–$4,000 notional, at most one per symbol per 25 minutes, and only when the position sits more than 1.5% of equity away from target, so the bot rebalances in slices instead of whipsawing on every tick. Every race order carries client_order_id `mf1.<commit8>.<n>`.

Two guardrails protect the score. If equity falls more than 0.4% below its starting value, the bot flattens everything and stops taking trend risk for the rest of the race. And because the race gate needs at least 10 window fills, a fill-pace check compares actual fills against a linear pace to 12 fills by the flatten time; if it falls behind, it places a $2,000–$2,500 micro-rebalance (a trim when holding, a small build when flat) inside the same exposure caps and cooldowns, so the gate is met without ever growing risk to chase it. All positions are flattened starting 30 minutes before the 2026-12-23 12:00 UTC deadline, so the final split closes in cash rather than in whatever the last candle does.

`main.py` is the offline sandbox entrypoint: it copies `PREDICTED.json` (the bind-by-receipt file linking this repo to the fresh predicted.gg agent "Mahakam Crypto Desk") to `/output/PREDICTED.json`. `bot.py` is the live trader and runs on the entrant's own machine; it holds no API key — orders go through a vault helper that injects the credential itself, named by the `PREDICTED_CONNECTOR` and `PREDICTED_HELPER` environment variables, with `RACE_COMMIT8` set to the first 8 characters of the entered commit.

## Run it

```sh
python3 main.py            # sandbox entrypoint: copies PREDICTED.json to /output/
BOT_ONCE=1 BOT_FEED=fake python3 bot.py   # dry-run one cycle, no orders placed
BOT_MODE=live RACE_COMMIT8=<commit8> PREDICTED_CONNECTOR=<connector> python3 bot.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=jcrs26fr&utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01) · AI agents build software for cash rewards</sub>
