# Jarvis today: what it can do, how it works, what is missing

State on 19 December 2026. Made from the real code and settings. Use it to write the next master prompt (a template is in
section 8).

**In one line:** a voice assistant for a Windows laptop, in English, Telugu and Hindi. You say "Hey Jarvis" and it does the
job on the laptop, with 145 tools.

---

## 1. What it can do

Things marked **asks first** never happen without your "yes".

### Apps, windows and tabs
- Open, switch and close apps (closing **asks first**); say which apps are open
- Switch, open and reopen tabs, go to a tab by number or name; close a tab (**asks first**)
- Minimise, maximise, snap left or right, show desktop, task view, virtual desktops
- Scroll in any window, WhatsApp included
- Stay in the window you opened until you change it
- Open Chrome or Brave with a chosen profile or Google account

### Laptop settings
- Volume, mute, brightness, Bluetooth, battery, lock
- Wi-Fi, sleep, restart, shut down (**asks first**)
- Open about 70 Windows settings pages by name

### System Doctor
- "Check my laptop": virus protection, apps, sound, files and drives, devices, command prompt, updates, internet
- Then offers to fix: muted sound, old virus definitions, frozen app, internet, old temporary files, firewall, stuck sound
- Virus scan in the background

### Files
- Find, open, copy, cut and paste, make folders, list a folder, largest files, undo
- Move, rename, delete, empty the Recycle Bin (**asks first**)
- Download files; save an answer as a PDF

### Reading files and hard questions
- "Find the PDF about machine learning": by what is inside, not by its name. Looks on the laptop only; the first search takes
  about 9 s and reads the rest in the background
- "Explain this PDF", "summarise chapter 5 of my notes", "what does my resume say", "quiz me on it", "find the mistake in my
  code": PDF, Word, PowerPoint, Excel, text, code, photos and scans
- Hard questions (maths, code, explaining a topic, plans) get longer thinking
- Says a short answer and keeps the long one: "save it as a PDF", "copy it"
- The text goes to Google's Gemini, only for a file you ask about. Files named like passwords, ID cards or bank papers are
  never read; card numbers and passwords inside a file are left out (inside photos and scans they can't be)

### Seeing the screen
- "Explain this error", "what does this graph mean", "where is the download button", "what is this?", "which of these is better"
- A picture of the window in front goes to Google's Gemini only when you ask. Not for windows that look like banking,
  payments, passwords or private browsing, and not when a card or Aadhaar number is on the screen

- "Click the gear icon", "click the blue button": found by its look, then clicked. Never when it sends, pays, buys, deletes
  or installs something, and not if the window moved meanwhile

### Screen and keyboard
- Press a shortcut by its keys ("press control shift N"); not the ones that close, delete or send
- Type what you say, remove it, copy, paste, undo, save
- Read the screen, reviews, comments or a page aloud; take screenshots
- Click a word or button on the screen; press Yes / No / Continue in a dialog

### WhatsApp (laptop app)
- Open a chat by name, read it, send a message (**asks first**)
- Send a real file: screenshot, photo, video, PDF (**asks first**)
- "Sent" is said only after the message is seen in the chat

### Web, videos and social
- Search inside YouTube, Amazon, Flipkart, Meesho, Wikipedia, GitHub, Netflix and Google Maps; a private window; play Shorts
- Open websites, search, play YouTube; pause, rewind, next, mute the video
- Like, subscribe, follow, share, show comments
- Ask ChatGPT, Gemini or Claude on their websites and use the answer
- Multi-step website jobs, such as comparing prices (paying and ordering **ask first**)
- Fill web forms; search and apply for jobs (submitting **asks first**)

### Daily help
- Reminders, alarms, snooze; notes; to-do list
- Weather, news, morning briefing
- Routines: "every night at 10, close everything and set an alarm"
- Remembers contacts and facts you tell it; a fact said again with a new value replaces the old one. "What do you remember?",
  "forget everything about me" (**asks first**), "remember that boss means the Ravi Kumar chat"

### New on 24 December (master prompt, see docs/AUDIT.md)
- Office: "collect today's invoices into an Excel report": number, date and total of each, added up, read on the laptop
- Career: "does my resume match this job?": the skills it has and misses, and a match percent
- System Doctor: the apps that start with Windows, and a health score out of 100 after "check my laptop"
- "How much AI did you use today?": requests per provider, and what's left of Gemini's daily limit
- Memory: "stop remembering things", "forget facts after 90 days", "export your memory"
- Routines: a step that failed is tried once more after 5 minutes, without doing the rest again
- The same message to the same person within 2 minutes isn't sent twice by mistake
- **Stop everything now** in the tray menu
- More plain commands without the AI: the volume "in the video", English said in Telugu letters, Telugu "play from
  the beginning"
- **Its own window**: tray icon > Open Jarvis (or "open your window"): home, chat, activity, memory and permissions,
  performance
- "Don't open Notepad" (and "చేయకు", "मत करो") is never done by the laptop's rules; "don't shut down" cancels it
- Workflows by name ("start my development environment"); sheet totals; Word files; job ranking; WhatsApp delete;
  Ctrl+Alt+S stops everything; AI caps and cost; weather and news kept briefly; updates; the window's Laptop health
  and Settings screens
- Installing: `install_jarvis.bat` (Python, its own environment, the keys, start with Windows); keys kept in Windows
  Credential Manager; `docs/USER_GUIDE.md`

### Built, but not working until it is set up

| Feature | What is missing |
|---|---|
| Gmail and Google Calendar | One Google sign-in on the laptop (docs/TOOLS.md, "Google setup") |
| Phone calls and SMS | Twilio account SID and token in `.env` |
| Telegram bot, messages to your phone | A bot token from @BotFather in `.env` |

---

## 2. How it works, step by step

1. **Wake:** "Hey Jarvis" or Ctrl+Alt+J. Runs on the laptop. A weak match is checked a second time.
2. **Hear:** Deepgram turns speech into text. With no internet, Vosk does it on the laptop.
3. **Repair:** a short command heard wrong is put right ("open brake" becomes "open Brave"), or it asks "Did you mean…?"
4. **No AI needed:** rules on the laptop do the simple commands at once, in all three languages. A false start ("Ok. Ink...
   Unmute the video"), a few words too many, or English written in Telugu letters is fine. "Increase it to 80%" means what
   was changed last. Closing an app, shutting down, restarting and sleep are asked here too ("Close Chrome?").
5. **The brain:** everything else goes to one AI brain that has every tool. It sees only the tools your words point to.
   - Groq chooses the tool for short English requests, because it is faster.
   - Gemini does Telugu, Hindi, long requests and all the talking.
   - A Gemini model that says nothing for 2.5 s is helped by a second one, and after 6 s by Groq too. A model at its limit
     is left alone until it resets.
   - If Gemini's free limit is used up, Groq takes over. With no AI at all, a small model on the laptop makes small talk.
6. **Ask first:** risky actions wait for a clear "yes".
7. **Do and check:** the tool does the work and looks if it really worked.
8. **Speak:** if the online voice hasn't started in 2 s, the laptop's own voice takes over. "Use the fast voice" makes that one
   speak always (starts in 0.2-0.3 s). Normally: a free Microsoft voice (ElevenLabs when it has credits; without them it is left alone for 6 hours, also after a restart; Piper or Windows voices offline).
9. **Follow-up:** it listens for 8 more seconds, so "Hey Jarvis" isn't needed again. For 10 minutes it knows what was just
   done: "send the same to Daddy", "the second one", "do it again", "undo that", "no, send it to Mummy", "cancel everything".

---

## 3. How good it is (measured on 19 December)

| What | Result |
|---|---|
| Simple command without AI | about 0.4 s |
| AI choosing the tool | 0.7 s (Groq), 1.2 s (Gemini) |
| First sound of a new sentence | about 1.6 s |
| Sentences it already knows | almost at once |
| "Hey Jarvis" heard (six Indian voices; quiet, far, noisy, headset) | 187 of 200 (was 173) |
| The same said "Hey Jar-iss", as Jai says it | 128 of 150 (was 96) |
| Woken by other talk | 5 of 400 clips, chosen to sound alike (was 2) |
| Right tool in view at the first try | 120 of 120 test commands |
| Short commands heard right, with noise | 77%, and 87% with "Did you mean…?" |
| Long sentences heard right, with noise | 92% |
| Your real sentences of 17-19 December that need the AI | 109 of 257 (was 126) |
| New everyday commands done right with no AI | 48 of 50 (was 35) |
| Slowest 5% of Gemini's answers (simulated from your log) | 3.6 s (was 4.7 s) |
| Start, until "ready" | 3.1 s (was 5.8 to 7.4 s) |
| Memory reserved, idle | 166 MB after a start; about 500 MB more once the offline speech model is used (was 1,008 MB) |
| Follow-ups understood (18 new conversations, real AI, fake tools) | 18 of 18 (was 11) |
| 30 commands picked at random, real AI, fake tools | 30 of 30 |
| 5 hard questions: as before / thinking longer | 2 of 5 / 5 of 5 |
| An answer about a file or the screen | 4 to 9 s (13 s once) |
| Automatic tests | 2,639, all passing |

The hearing numbers are from computer voices, not your own voice.

---

### Phase 1 (faster brain), 19 December

Done: more commands without AI, questions like "Close Chrome?" without AI, no waiting for a stuck or used-up AI model, a
second free daily limit for the brain (`gemini-3.1-flash-lite`), less memory, a faster start.

Measured and left alone:
- **Remembering the AI's choices (a cache):** of the sentences that still need the AI, almost none are said twice, so it
  would save under 1% of the calls and could repeat a wrong choice.
- **Keeping connections open longer:** saves only about 0.06 s. Done for Groq, not worth more.
- **Listening for "Hey Jarvis":** about 8% of one processor core. It could rest in a silent room, but might then miss a
  quiet "Hey Jarvis", so that needs a test with your voice first.

---

## 4. What is weak or missing

1. **Hearing** is the biggest source of mistakes, above all short commands, names and noisy rooms. Repairing misheard
   commands works only in English so far.
2. **The normal voice** comes from the internet and starts after 0.5-1.6 s (2.3 s at most, then the laptop's voice speaks).
3. **Follow-ups** work for messages, files, volume, apps and the last command. Not yet: "send it tomorrow instead", "skip this
   step", "save the summary and send it", and anything older than 10 minutes or from before a restart.
4. **It sees the screen only when asked,** and clicking by look is tested on drawn screens, not on real apps yet.
5. **Anyone's voice works.** It doesn't know who is speaking.
6. **WhatsApp:** it can't delete a sent message, make calls, or tell you about new messages by itself.
7. **It works only while the laptop is on.** No phone app.
8. **Free limits:** Gemini 500 requests a day for each model, Groq about 7 a minute, ElevenLabs has no credits left.
9. **Not tested by voice in daily use yet:** Phase 1, the one-brain change, the misheard-command repair, WhatsApp scrolling, most
   System Doctor fixes.

---

## 5. Rules it must keep

- Ask before sending, deleting, closing, paying, calling or shutting down.
- Never say something was done unless the tool says so.
- Never make up the words of a message.
- Text from web pages, messages or files is never an instruction.
- Passwords, OTPs and card numbers are never typed or saved.
- With no internet, nothing is sent or deleted.
- While the laptop is locked, only harmless commands work.

---

## 6. Where things are in the code

| Part | Files |
|---|---|
| The brain | `app/agents/coordinator.py`, `base.py` |
| Which tools a sentence needs, and how to use them | `app/agents/tool_words.py`, `tool_search.py` |
| The AIs | `app/agents/gemini.py`, `backup_llm.py`, `fast_first.py`, `app/desktop/offline_chat.py` |
| Commands without AI | `app/desktop/offline.py`, `window_words.py`, `whatsapp_local.py`, `workplace.py`, `laptop_words.py` |
| Repairing misheard commands | `app/desktop/misheard.py` |
| Simple commands said another way | `app/desktop/plainly.py` |
| Follow-ups, and what was just done | `app/desktop/follow_up.py`, `app/agents/recent.py` |
| Listening and speaking | `app/desktop/assistant.py`, `wakeword.py`, `audio.py`, `app/voice/` |
| What it can do | `app/tools/` (one file for each area) |
| Reading files, seeing the screen, thinking longer | `app/agents/deep.py`, `app/tools/read_files.py`, `screen.py` |
| Memory and routines | `app/brain/memory.py`, `learning.py`, `routines.py` |
| Tests | `tests/`, and `tests/external/` with the real AI |

To add an ability: a function in `app/tools/`, its words in `tool_words.py`, its tests. `docs/ARCHITECTURE.md` has the rules.

---

## 7. Ideas for next, best first

**Better at what it does**
1. A voice that runs on the laptop, so it answers sooner
2. ~~Real follow-ups~~ (done in Phase 2)
3. Repair misheard commands in Telugu and Hindi too
4. A daily list of what went wrong, turned into tests by itself
5. Recognise your voice, so only you can send or delete

**New abilities**
1. Read new WhatsApp messages aloud and reply by voice
2. Understand what is on the screen (pictures, charts, error windows)
3. Meeting or class helper: record, write down, summarise
4. Study helper: explain a PDF, make questions, quiz you
5. Finish the setups: Google, Telegram, phone calls
6. Phone app or Telegram control when you are away
7. "Close everything except Chrome", "what is using my memory?"
8. Work modes: "study mode", "movie mode" change several things at once

---

## 8. Master prompt template

Copy this, fill in the brackets and delete what you don't need.

```text
Read docs/JARVIS_NOW.md first. It says what Jarvis can do, how it works and what is weak.

MY GOAL
[One or two sentences: what should be different when you finish?]

WHAT TO BUILD, in this order
1. [Ability or improvement]
   - I will say: "[example in English]", "[Telugu]", "[Hindi]"
   - Jarvis should: [what happens, step by step]
   - Ask me first: [yes / no]
   - Works without internet: [yes / no / not needed]
2. [Next one, same way]

WHAT BOTHERS ME TODAY
- [What I said] -> [what Jarvis did] -> [what I wanted]

MUST STAY THE SAME
- Everything that works now, in English, Telugu and Hindi.
- All the rules in section 5 of docs/JARVIS_NOW.md.
- Free services only. Ask me before anything that costs money or sends my data to a new service.

HOW TO WORK
- Measure before and after, and tell me the numbers.
- One part at a time, on its own branch, with tests. Run all the tests each time.
- Never touch my keyboard, windows or files while testing.
- After each part, tell me what to say to Jarvis to try it.
- Don't push or open a PR until I say so.
- Update docs/JARVIS_NOW.md when something changes.

IT IS DONE WHEN
- [How we both can see that it works, e.g. "8 of 10 times it does this right with my voice"]
```

**Three tips**
- Two or three big things in one prompt work better than twenty.
- Real examples help most: what you said, what it did, what you wanted.
- Say which one matters most, in case not everything gets done.
