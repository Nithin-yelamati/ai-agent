# /brag plan: Jarvis (ai-agent)

**What it is:** a voice assistant that actually runs your laptop: say "hey Jarvis" and it opens apps, plays things, makes phone calls and reports back, in English, Hindi and Telugu.
**For:** people who want to talk to their laptop instead of clicking through it.
**What sets it apart:** it does things, not just answers; understands mixed Telugu/Hindi + English; phones people for you; asks before risky actions.
**Best claim:** "Call X, ask Y, report back to me."
**Visual hook:** the real tray icon (green dot) waking up to "hey Jarvis".
**Real UI shown:** the floating desktop widget from `app/desktop/widget.py` (same colours #111827 / #f9fafb / #9ca3af, state dot #22c55e / #3b82f6, rows You / Doing / Assistant, "Done: open app" tool lines) and the tray icon colours from `app/desktop/background.py`.
**Tone:** default: punchy, clean, a little cinematic. Inter (stand-in for Segoe UI, which isn't on this machine).
**Share caption:** "We built Jarvis: say 'hey Jarvis' and our laptop opens apps, makes phone calls and reports back, in English, Hindi and Telugu."

**Privacy:** no keys, phone numbers, PIN, Firebase project ID or team names. Contacts ("Amma", "Ravi") are the README's own example names, used as fictional stand-ins.

## Music
120 BPM (beat = 0.5 s, bar = 2 s), A minor: Am – F – C – G loop, 10 bars. Pad + hats in bar 1, full kit from 2.0 s. Every cut lands on a beat.

## Storyboard (20.0 s, 1920×1080, 30 fps)
| # | Time | Scene | On screen |
|---|---|---|---|
| 1 | 0.0–2.5 | Hook | Dark desktop, taskbar, tray dot. "hey Jarvis" types in huge; tray dot turns green to blue. |
| 2 | 2.5–6.0 | Reveal | Widget (scaled up). Listening → You: "open VS Code and play lo-fi on YouTube" → Working on it… → Done: open app / Done: play youtube → Assistant: "Done, sir." Headline: "Say it. Your laptop does it." |
| 3 | 6.0–10.0 | Languages | "English. Hindi. Telugu. Mixed." Three chips on beats: "Call Amma" / "Mummy ko call karo" / "Ammaki phone chey" → one card: "Calling Amma…" |
| 4 | 10.0–14.0 | Phone calls | "It makes the call. You get the answer." Call card: Jarvis → Ravi, task "Did you take your evening tablets?" → SMS: "Ravi: Yes, took them after dinner." |
| 5 | 14.0–17.0 | Safety | Widget: You: "shut down the laptop" → Assistant: "Shut down the laptop? Unsaved work will be lost." Headline: "Asks before anything risky." |
| 6 | 17.0–20.0 | Outro | Big tray icon cycling green/blue/orange, "Jarvis" + "Talk to your laptop. It does the rest." |

Transitions: old content out (0.25 s), then new in: dip through the background, no muddy crossfades.
