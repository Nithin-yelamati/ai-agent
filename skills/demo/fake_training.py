#!/usr/bin/env python3
"""A pretend training run for the notify-when-done demo video: prints progress, then fails or succeeds.

    python skills/demo/fake_training.py            # about 20 seconds, then fails with a clear error
    python skills/demo/fake_training.py --works    # the same, but finishes successfully
    python skills/demo/fake_training.py --seconds 5
"""

from __future__ import annotations

import sys
import time


def main(argv: list[str]) -> int:
    seconds = float(argv[argv.index("--seconds") + 1]) if "--seconds" in argv else 20.0
    works = "--works" in argv
    epochs = 10
    print("Loading dataset: 12,000 images", flush=True)
    if not works:
        print("Traceback (most recent call last):", flush=True)
        print('  File "train.py", line 42, in load_labels', flush=True)
        print("FileNotFoundError: labels.csv is missing, so 300 images have no label", flush=True)
        print("Carrying on without them.", flush=True)
    for epoch in range(1, epochs + 1):
        time.sleep(seconds / epochs)
        print(f"epoch {epoch}/{epochs}  loss {1 / epoch:.3f}  accuracy {0.6 + epoch * 0.03:.2f}", flush=True)
    if works:
        print("Saved model.pt", flush=True)
        return 0
    print("Saving model.pt ... stopped: the model is incomplete without the labels.", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
