"""Laptop assistant: talk to it through your mic, it answers through your speakers.

Run:  python -m app.desktop            (wake word "hey jarvis")
      python -m app.desktop --mode push (press Enter, then speak)
      python -m app.desktop --mode text (type instead of speaking; for testing)
"""

import os

# numpy's and scipy's maths library (OpenBLAS) keeps a working buffer for every processor core, about 240 MB each on 8
# cores (measured 19 Dec 2026), for big matrices Jarvis never has. Must be set before numpy is imported.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
