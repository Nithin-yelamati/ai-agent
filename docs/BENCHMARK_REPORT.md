# Benchmark report

Measured with `python -m app.desktop.benchmark` over Jarvis's own log on 24 Dec 2026. It's read-only and replays the
words people said through today's laptop rules without doing anything. "Typical" is the median; "p95" means only
5 requests in 100 took longer. No competitor numbers are given: they weren't measured on the same tasks.

## Speed

| | All of December (543 requests) | Since 17 Dec (430) |
|---|---|---|
| First answer without the AI | 0.37 s typical, 7.3 s p95 | 0.37 s, 7.3 s |
| First answer with the AI | 3.28 s, 15.0 s | **2.84 s, 13.8 s** |
| Voice starts after the answer | 0.92 s, 2.3 s | 0.92 s, 2.3 s |
| End of the words noticed | 0.73 s, 2.8 s | 0.73 s, 2.8 s |
| From "Hey Jarvis" to listening | 0.16 s, 0.19 s (45 wakes) | same |
| Choosing the step on the laptop | 2.9 ms, 10 ms | 2.7 ms, 13 ms |

The prompt's target for choosing locally is under 100 ms, and it's met. The choosing time rose from 1.5 ms at the
baseline because the rules now check more first (negations, answers). A request with the AI typically costs 1 call,
and 5–6 at p95.

## How much the laptop does by itself

The same sentences, replayed through the rules of each version:

| | Commands done without the AI |
|---|---|
| Baseline (start of 24 Dec) | 43% |
| After the master prompt | 45% (all of December), 50% (since 17 Dec) |

Yes, no, okay and the wake word (13–15% of what is said) are counted apart: what they mean depends on what was
asked.

## Understanding (the laptop's command reader)

| Set | Right | Wrong action |
|---|---|---|
| held_out_2 (150, new; 92.0% on first sight, before the fixes it showed) | 99.3% | 0 |
| test (200) | 99.0% | 1 |
| check (144) | 99.3% | 1 |
| real world, English (60) | 95.0% | 0 |
| real world, Telugu (30) | 96.7% | 1 |

## Reliability

| | |
|---|---|
| Replies saying it didn't work | 10–12% (mostly the AI's free limit or no internet, see docs/AUDIT.md) |
| No reply | 4–8% (almost all: the owner spoke again, so Jarvis listened) |
| Same words said again within 2 minutes | 3% |
| Wake word | 45 accepted, 304 near misses turned down by the second check |

## Not measured yet

- Jarvis's own processor and memory use: written to the log every 5 minutes from this version on
  (`app/desktop/resources.py`); run the benchmark again after a day.
- Speech recognition accuracy and false wakes with background noise: they need recorded test audio.
- API cost per task: shown once `AI_PRICES` is set (the free tiers cost nothing).
