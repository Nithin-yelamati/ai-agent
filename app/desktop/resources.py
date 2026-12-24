"""How much of the laptop Jarvis itself uses, written to its log every few minutes (Jai Surya; master prompt phase 15).

    resources cpu=1.2% memory=310MB

python -m app.desktop.benchmark (and the window's Performance screen) turns these lines into typical and highest
numbers. Uses psutil when it is installed; without it nothing is measured. RESOURCES=off switches it off.
"""

from __future__ import annotations

import asyncio
import logging
import os

log = logging.getLogger(__name__)

EVERY = 300.0  # seconds between two measurements


def enabled() -> bool:
    return os.environ.get("RESOURCES", "on").strip().lower() not in ("off", "0", "false", "no")


def sample(process) -> tuple[float, float]:
    """(processor %, memory in MB) of this process since the last sample, over all the laptop's cores."""
    cpus = os.cpu_count() or 1
    return process.cpu_percent(interval=None) / cpus, process.memory_info().rss / 1_048_576


async def watch(every: float = EVERY) -> None:
    try:
        import psutil
    except ImportError:
        log.info("resources: psutil isn't installed, so Jarvis's own processor and memory use isn't measured")
        return
    process = psutil.Process()
    process.cpu_percent(interval=None)  # the first reading only starts the count
    while True:
        await asyncio.sleep(every)
        try:
            cpu, memory = await asyncio.to_thread(sample, process)
        except Exception:
            log.debug("resources: couldn't measure", exc_info=True)
            continue
        log.info("resources cpu=%.1f%% memory=%.0fMB", cpu, memory)
