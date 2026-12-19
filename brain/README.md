# Offline commands: the test sentences and the score

Jarvis understands simple commands on the laptop with rules, not a model:

- `app/desktop/offline_commands.py`: which command the words mean (or "none")
- `app/desktop/command_args.py`: its details (levels, times, names, the text of a reminder)
- `app/desktop/command_checks.py`: what is never believed (wrong level, wrong hour, several steps, messages to people)
- `app/desktop/offline_brain.py`: when they are used, and what is never done from here

```
python -m brain.evaluate                      # every set
python -m brain.evaluate check.jsonl --show 10
```

| Set | What it is | Right | A different command |
|---|---|---|---|
| `real_world.jsonl` | 60 English sentences | 95% (57) | 0 |
| `real_world_telugu.jsonl` | 30 Telugu sentences | 97% (29) | 0 (one right command with a bigger step) |
| `check.jsonl` | 144: written for this in four ways of speaking, and real ones from Jarvis's log | 99% (143) | 0 |
| `test.jsonl` / `train.jsonl` | made from templates; used to write the rules, so not a fair score | 99% | - |

About 1 ms a sentence, no download, no extra memory. The first score on the two `real_world` sets, before the rules
were tightened on Jarvis's own log, was 97% and 97%. Some of their sentences were known from the ported rule tests,
so expect a little less in real use. When it isn't sure it says "none", and Gemini (or "I can't do that offline")
answers.

Two small models were tried for choosing the command from the same short list (19 Dec 2026, 120 sentences): Qwen3 0.6B
got 56% right with 17 wrong actions, Gemma 3 1B 60% with 17. The rules got 99% with none.

The sentences and most checks come from AI Lite's `brain` folder (same owner).
