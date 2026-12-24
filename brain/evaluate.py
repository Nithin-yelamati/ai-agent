"""Score Jarvis's offline commands: python -m brain.evaluate [file.jsonl ...] [--show N]

    right   - the same command with the same details (capital letters don't count)
    missed  - said "none" although it was a command (harmless: Gemini, or "I can't do that offline")
    WRONG   - something else would have been done
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

DATA = Path(__file__).with_name("dataset")


def same(a: dict, b: dict) -> bool:
    def low(args: dict) -> dict:
        return {k: v.lower().strip() if isinstance(v, str) else v for k, v in args.items()}
    return a["tool"] == b["tool"] and low(a.get("args", {})) == low(b.get("args", {}))


def score(path: Path, understand, show: int = 0) -> dict:
    out, took, examples = Counter(), [], {"missed": [], "WRONG": []}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        start = time.perf_counter()
        got = understand(row["text"])
        took.append(time.perf_counter() - start)
        kind = "right" if same(got, row) else "missed" if got["tool"] == "none" else "WRONG"
        out[kind] += 1
        if kind != "right":
            examples[kind].append((row["text"], row["tool"], row.get("args", {}), got["tool"], got["args"]))
    n = sum(out.values())
    took.sort()
    print(f"{path.name:26} {out['right'] / n:6.1%} right ({out['right']}/{n}), {out['missed']} missed, "
          f"{out['WRONG']} WRONG, {took[n // 2] * 1000:.1f} ms (slowest {took[-1] * 1000:.0f})")
    for kind, rows in examples.items():
        for row in rows[:show]:
            print("   ", kind, *row)
    return out


if __name__ == "__main__":
    from app.desktop.offline_commands import understand

    args = sys.argv[1:]
    show = int(args.pop(args.index("--show") + 1)) if "--show" in args else 0
    every = ("held_out_2.jsonl", "real_world.jsonl", "real_world_telugu.jsonl", "check.jsonl", "test.jsonl",
             "train.jsonl")
    files = [Path(a) for a in args if a != "--show"] or [DATA / f for f in every]
    for f in files:
        score(f if f.exists() else DATA / f, understand, show)
