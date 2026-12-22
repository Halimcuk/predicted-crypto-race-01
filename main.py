#!/usr/bin/env python3
"""Sandbox entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

Runs offline under Python 3.13. The live bot is bot.py and runs on the
entrant's own machine; this file only hands the bind-by-receipt file to
the grader. If PREDICTED.json is not present yet (pre-bind), it says so
and exits cleanly.
"""
import os
import shutil
import sys


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [os.path.join(here, "PREDICTED.json"), "/bot/PREDICTED.json",
                  os.path.join(os.getcwd(), "PREDICTED.json")]
    src = next((p for p in candidates if os.path.isfile(p)), None)
    if src is None:
        print("PREDICTED.json not present yet (agent not bound); nothing to copy")
        return 0
    out_dir = "/output" if os.path.isdir("/output") else os.environ.get("OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, "PREDICTED.json")
    shutil.copyfile(src, dst)
    print(f"copied {src} -> {dst} ({os.path.getsize(dst)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
