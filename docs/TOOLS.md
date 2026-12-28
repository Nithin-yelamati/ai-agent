# Tools & the desktop app (Jai Surya)

Two specialist agents use the tools in `app/tools/` (one module per area, Contract 3 in
[ARCHITECTURE.md](ARCHITECTURE.md)):

| Agent | Tools |
|---|---|
| **Laptop** (`app/agents/laptop.py`) | `apps` open/close/switch/list · `system` volume, brightness (set or brighter/dimmer), Wi-Fi, Bluetooth, lock, sleep, shutdown · `files` find/open/move · `screen` screenshot, read the screen (OCR) · `keyboard` type text, safe shortcuts (copy, paste, undo, save) · `browser` search, open site, play YouTube, browser tabs and media keys · `forms` fill in web forms |
| **Daily** (`app/agents/daily.py`) | `reminders` reminders + alarms · `notes` notes + to-dos · `briefing` weather, news, morning briefing · `google` Calendar + Gmail · `whatsapp` send / open chat |

They're split so that each LLM picks from a short list of tools. Anything that deletes, sends, shuts down or can
lose work asks first (`confirm=`).

## Setup

```bash
pip install -r requirements-desktop.txt   # Pillow (screen), Google client libraries, Playwright (forms)
```

Check like CI before pushing. CI installs only `requirements-dev.txt`, so a test that quietly needs
Pillow or the Google libraries passes on your laptop and fails on the PR. A second venv with just
those packages (`.venv-ci/`, git-ignored) catches that:

```bash
python -m venv .venv-ci                                   # Python 3.12, like CI
.venv-ci/Scripts/python -m pip install -r requirements-dev.txt
.venv-ci/Scripts/ruff check . && .venv-ci/Scripts/python -m pytest -q
```

`.env`:

| Setting | What it does |
|---|---|
| `HOME_CITY` | default city for weather and the morning briefing |
| `AGENT_DATA_DIR` | where reminders, notes and the Google login live (default `~/.ai-agent`) |
| `GOOGLE_CLIENT_SECRETS` | path to the Google OAuth client file (default `<data dir>/google_client_secret.json`) |

### Google Calendar + Gmail (once per laptop)

1. [Google Cloud console](https://console.cloud.google.com/) → our project → **APIs & Services**:
   enable **Google Calendar API** and **Gmail API**.
2. **OAuth consent screen**: External, add your Gmail as a *test user*.
3. **Credentials → Create credentials → OAuth client ID → Desktop app**. Download the JSON to
   `~/.ai-agent/google_client_secret.json` (or point `GOOGLE_CLIENT_SECRETS` at it).
4. `python -m app.tools.google` → sign in in the browser. The login is saved to
   `~/.ai-agent/google_token.json`. **Never commit or share either file.**

Scopes: read/write calendar events, read Gmail, send Gmail. Replies always ask first.

## How the tricky bits work

- **Reminders and alarms** are Windows scheduled tasks (Task Scheduler → `AIAgent` folder). At the set time
  they run `app/tools/notify.ps1`, which shows a notification. Reminders are also spoken; alarms ring until
  you dismiss them. They work after a restart and when the assistant isn't running. The text lives in
  `reminders.json`, and the task only gets an id, so nothing the user says ever becomes part of a command.
  Repeats: every day, every weekday (Mon–Fri), every weekend (Sat and Sun), or every week.
  If you move the repo folder, set the reminders again.
- **Wi-Fi / Bluetooth** use Windows' radio switches (the same as Quick Settings), so they don't need admin
  rights. Turning Wi-Fi *off* waits 8 s, so the assistant can still say that it did it.
- **Read the screen** takes a screenshot of the main screen, runs Windows' built-in OCR (offline, no key)
  and deletes the image straight away.
- **WhatsApp** has no API for personal accounts. `send_whatsapp` opens the chat with the message typed
  in and presses Enter **only if WhatsApp is the window in front**; otherwise it leaves the message unsent
  and says so. Reading WhatsApp messages isn't possible this way.
- **Weather and news** use free sources with no keys: Open-Meteo, and Google News RSS in en/hi/te.
- **Browser** tools open in the browser the owner names ("YouTube in Brave"), else the browser in front,
  else the one opened last, else the default one. When that browser is in front they use the tab that's
  open (Ctrl+L, the address, Enter), so "open Brave" then "open YouTube" stays in one tab; `new_tab`
  only when asked. Chrome/Brave/Edge profiles are read from `Local State`; the one chosen is remembered
  in `browser_profiles.json` and used the next time that browser opens.
  `play_youtube` plays the top result, or `result=2` for the second; with no query it reuses the last
  search, and with no result either it plays the one after the last ("play another video").
  `youtube_choices` lists the top titles so the assistant can ask which song when several fit. `browser_control` works in the owner's own open browser: new/close/
  reopen tab, next/previous tab, go to tab N, back, forward, reload, scroll, zoom, fullscreen. It never
  sends keys to a different browser than the one named. `play_pause`, `next_track` and
  `previous_track` are media keys, so they also pause or skip Spotify and videos without a window.
- **Keyboard**: `type_text` never presses Enter (new lines are Shift+Enter). `press_shortcut` only knows
  copy, paste, cut, undo, redo, select all, save, find and Escape: never Enter, Alt+F4 or Ctrl+W.
- **Web agent**: `web_type` with `press_enter` refuses chat, comment and post boxes, because Enter would
  send them; the Send / Post button goes through `web_click_final`, which asks first.
- **Telegram**: texts longer than one Telegram message are sent in up to 5 parts, cut at line breaks.
- **Follow-ups** ("it", "the second one"): the tools remember what was just used, so a follow-up doesn't
  depend on the model remembering an id. `close_app` / `switch_to_app` with "it" = the app opened last;
  `open_file` takes "the second one" from the last `find_file`; `complete_todo` / `remove_todo` and
  `cancel_reminder` take "the second one" in the order the list was read out, and "it" = the one just
  added or set. Calendar events work the same way: `cancel_event` (asks first) and `move_event` ("move
  it to 5 pm" keeps the event's day and length; all-day events can't be moved to a time).
  `delete_note` takes "it" (the note just saved, or the only one found) and "the second one" from
  `find_notes`. Emails can also be picked by sender or subject words ("the mail from Ravi"); when two
  fit, the assistant asks. Lists come back numbered (events, reminders, notes, to-dos, files, emails)
  so "the second one" is the one read out second. `recent_files` gives the newest files in a folder
  ("my latest download"), skipping half-finished downloads.
- **Snooze**: `snooze_reminder` sets the reminder or alarm that went off in the last half hour again
  in N minutes (default 10). Offline mode understands "snooze", "snooze it for 5 minutes" and "five
  more minutes" too. `play_youtube` with `again` replays the video just played. When it isn't clear (nothing opened yet, "the fifth one" of three) they return an error
  that tells the agent to ask, instead of guessing. Words match whole words: "am" doesn't match "Amma".
- **Failures say so**: no browser could start, a file with no app to open it, a file in use when moving
  it, a screenshot on the lock screen, Windows refusing to lock: each comes back as a plain error the
  assistant can read out, never as "done".

## Filling in web forms

> "Fill in the registration form at example.com/register with my details."

1. **`open_form_page`** opens the link in the **assistant's own Chrome window** and lists the fields
   (label, type, options, required). Chrome doesn't let programs take over your everyday window, so the
   assistant has its own window with a saved profile (`<data dir>/browser-profile`). Log in to a site there
   once and it stays logged in. It uses your installed Chrome (or Edge), so there's no extra download.
2. **`get_my_details`** fetches your saved details (name, email, phone, address...), and **`fill_form`** fills
   everything it can in one go. This works for text boxes, dropdowns, radio buttons, checkboxes, dates,
   Google-Forms-style buttons, custom dropdowns (the type-to-search or click-to-open lists on Workday,
   Greenhouse and React sites: it opens the list and clicks the closest option, or says which options there
   are), and file uploads ("resume" means your saved one; an "Upload resume" button with no file box behind
   it works too, and no Windows file dialog appears).
3. It tells you what's **still required** and asks you for it, and offers to remember new details
   (`save_my_details`).
4. **`submit_form`** only runs after you say yes. Then it reads back what the page says, e.g. "Thanks, you're
   registered".

Never filled, even if you ask: **passwords, OTPs, card numbers, CVVs, PINs**. They're marked secret, and
you type them in that window yourself. Saved details stay on the laptop (`profile.json`). Passwords, card
details and ID numbers (Aadhaar, PAN, passport) are never saved. Field matching is strict ("Shoe size" will
never fill "Size").

Limits: CAPTCHAs are for you to solve, and a dropdown that isn't marked up as one for screen readers
(no `role=combobox` / `role=option`) needs "click on ..." twice: once to open it, once on the choice. For a multi-page form, say "next" and it submits the page (after a yes)
and reads the next one.

## Doing things on screen: comment, write, copy, ask an AI

> "Comment 'awesome song' on this video." "Write in Notepad: buy milk." "Ask ChatGPT for a leave letter and
> put it in Notepad." "Fill this form" (already open in your own browser).

- **`click_on_screen`** (`app/tools/screen.py`) clicks words it can see, in any app or page: a box ("Add a
  comment", "First name"), a link or a button. It reads the screen with Windows OCR, finds the words on one
  line, and clicks their middle. Display scaling (125%, 150%) is handled. If the words show up several
  times it asks which one (a line that is exactly those words, like a button, wins).
- **`send_now`** is the only way to press **Send / Post / Comment / Reply / Pay** or **Enter**, and the owner
  is asked first ("Press Comment now to send or post it?"). `click_on_screen` refuses those buttons.
- **`read_clipboard`** / **`copy_to_clipboard`** (`app/tools/keyboard.py`) read and set copied text;
  `press_shortcut` also has `next_field` / `previous_field` (Tab / Shift+Tab) to move between form boxes.
- **`ask_ai_website`** (`app/tools/ai_sites.py`) types the question into ChatGPT, Gemini, Claude, Copilot,
  Perplexity, DeepSeek or Grok in the assistant's own browser window, waits until the answer stops growing,
  and returns it, so the assistant can say it, copy it or type it into another app. If a site wants a
  login, log in once in that window.
- **`take_screenshot`** captures the whole screen, just the window in front ("screenshot of this window"),
  or an area you drag over ("snip", opens Windows+Shift+S). With `copy` ("take a screenshot and copy it")
  the picture also goes on the clipboard, ready to paste in a chat or email. All of these work offline too.
- The Laptop agent chains these (up to 10 steps), and when you ask it to write, comment or post without
  saying the words, it asks "What should I write?" instead of making them up.

Limits: it only sees the main screen, and only text (an icon with no words can't be clicked). Words in a
small or unusual font may not be read; then say a nearby label, or scroll and try again.

## Files, downloads and PDFs

> "What's in my downloads?" "Rename it to budget 2025." "Cut this file... paste it in documents."
> "Download it." "Ask ChatGPT for a leave letter, then save it as a PDF." "Copy it."

- **Files** (`app/tools/files.py`): `list_folder`, `copy_file`, `rename_file` (keeps the extension; asks
  first), `new_folder`, `delete_file` (to the Recycle Bin, so it can be restored; asks first, and never a
  whole Documents/Downloads folder), and `cut_or_copy_file` then `paste_file` (a cut file moves once, a
  copied one can be pasted again). Nothing ever overwrites a file: a second copy is "name (2).ext".
- **Downloads** (`app/tools/downloads.py`): `download_file` saves any file link (PDF, ZIP, APK, installer,
  video file...) into Downloads. Small files finish before the reply; big ones keep going in the background
  and a Windows notification says when they're done (`download_status` for progress). Links to web pages
  are refused instead of saving HTML; videos inside YouTube, Instagram and other apps can't be saved this way
  (use the app's own Download button where there is one: `click_on_screen`). Downloaded programs are never
  run. `download_from_page` clicks the download link on the page in the assistant's browser window, e.g. a
  file ChatGPT made.
- **AI answers** (`app/tools/ai_sites.py`, `app/tools/documents.py`): `copy_ai_answer` copies the last
  answer; `save_document` saves it (or any text) as a PDF or .txt in Documents, named from its first line.
  PDFs are printed by Chrome in the background, so Telugu and Hindi come out right.

## Laptop health, space and "what did you do?"

> "How much battery?" "How much space is left?" "Why is the laptop slow?" "What's taking space in
> Downloads?" "Empty the Recycle Bin." "Undo that." "What did you do today?" "Send it to my phone."

| Say | Tool | Notes |
|---|---|---|
| "how much battery?" | `battery_status` | Answered at once, without the AI (also "బ్యాటరీ ఎంత ఉంది", "बैटरी कितनी है"). |
| "how much space is left?" | `disk_space` | Every fixed drive; warns when one is under 10% free. |
| "check yourself", "are you working?" | `self_check` | Answered at once, without the AI, online or offline: microphone (sending sound? muted?), internet, whether the Gemini and Deepgram keys work (a free request each; keys are never said), offline listening, the Gmail/Calendar sign-in and the hourly send limits. A slow service is mentioned, not called broken. Also `python -m app.tools.health`. |
| "switch tab", "previous tab", "new tab", "tab 3", "reopen tab", "close tab" (asks first), "switch tab to Gmail" | `tab_control`, `close_tab`, `switch_tab_to` | With no AI, in English, Telugu and Hindi ("టాబ్ మార్చు", "अगला टैब"). Looks at the window before and after: if the tab didn't change, it says so. A name is looked for among the browser's tabs, then the open apps. |
| "switch window", "minimise", "maximise", "snap left", "show desktop", "task view", "new virtual desktop" | `window_control` | The same: no AI, three languages, and only "done" when Windows shows it happened. |
| "open downloads", "open my documents" | `open_folder` | Always the folder, never an app. "Open downloads. Scroll." is two commands: one after the other, and the scroll is for that window (`scroll_window`). |
| "type hello", "type" (asks what), "remove the message", "send it", "send hello" in an open WhatsApp chat | `type_text`, `clear_typed_text` | No AI, three languages. They happen in the window the owner opened (`app/desktop/workplace.py`): it stays the place of work until they say or click otherwise; a window that came up by itself is put behind it. "send hello" asks first |
| "send this screenshot to daddy", "send the last video", "copy that photo and paste it in this chat", "send a file to Ravi" (asks which) | `send_whatsapp_file` | No AI, three languages. The file is found first and asked about by what it is ("the video from 30 June"), pasted into the chat, and sent only when WhatsApp shows it attached. A path is never sent as a message |
| "check my laptop", "run diagnostics", "any virus?", "check my audio", "any problem in my apps / folders / command prompt" | `check_laptop` | Asks Windows (about 7 s for everything, 1-3 s for one part), with no AI: virus protection and firewall, apps that keep crashing and blue screens, memory, speaker and microphone (there, muted, too low, driver), disks, free space and your folders, devices, Command Prompt and PowerShell, updates, internet. Says the problems first and what to do. It only looks: it never fixes, deletes or runs anything. Also `python -m app.tools.diagnostics [audio]`. |
| "yes" after a check, "fix the problems", "ప్రాబ్లమ్స్ ఫిక్స్ చెయ్యి", "प्रॉब्लम ठीक करो" | `fix_laptop` | With no AI and no internet, three languages (`app/tools/doctor.py`). Only its own fixed list: unmute, levels, virus definitions, a frozen app, DNS, old temporary files, firewall and audio service (Windows asks permission). Always a yes first, and every fix looks again before it says done |
| "scan for viruses", "scan my downloads" | `scan_for_viruses` | Windows Defender's quick scan (or of one folder) in the background; the result is said when it's done. Defender handles what it finds in its usual way. |
| "what are you doing?", "is it done?" (while it works) | none (`narrate.report`) | The step under way and for how long. The small window on the screen shows each step and a seconds counter until the work is done. |
| "I said lofi music, not lovely music", "what words have you learned?", "forget the word lovely music" | none (`app/desktop/learned.py`) | A word heard wrong is heard right from then on, and the last request is done again as it was meant. Yes, no, stop, commands, numbers and people's names can't be taught away. |
| "send the link to Ravi" (after a video) | `send_whatsapp_to` | The link of the video Jarvis just played; asked first. |
| "open bluetooth settings", "open windows update", "open device manager" | `open_settings` | About 70 pages of Windows Settings and Windows' own tools, so you can change it there. |
| "why is it slow?" | `system_usage` | Processor and memory use, and the apps using the most memory. |
| "what's taking space in Downloads?" | `largest_files` | Biggest files and the folder's total. Read-only: it never deletes. Say "delete the second one" after, and that asks first. |
| "how full is the Recycle Bin?" / "empty it" | `recycle_bin`, `empty_recycle_bin` | Emptying always asks first: it can't be undone. |
| "undo that" | `undo_file_change` | Puts back the last move or rename, for 10 minutes. |
| "what did you do today?" | `recent_activity` | Reads the activity log (`<data dir>/activity.jsonl`, newest 2000 tool calls, secrets hidden). |
| "send it to my phone" | `send_file_to_my_phone` | The last file, screenshot or download, by Telegram (photos up to 10 MB, files up to 50 MB). |
| "which jobs did I apply to?" | `list_applied_jobs` | Every Apply / Submit pressed on a job page; applying again to the same job warns first. |
| "stop listening for 20 minutes" | (offline brain) | Mutes the wake word, up to 2 hours (also "వినడం ఆపు", "सुनना बंद करो"). Unmute in the tray ends it sooner. |

## Social media and WhatsApp by name

Say these with the video or post in front:

| Say | What happens |
|---|---|
| "like this video", "subscribe", "follow him", "save it", "share this" | Presses the real button (also icon-only ones) and checks it changed. "Like" never un-likes: if it's already liked it says so. If the site wants a sign-in, it says that instead of "done". |
| "unlike", "unsubscribe", "unfollow" | Undoes it, answering YouTube's "are you sure?" box. |
| "show / read the comments" | Scrolls to (or opens) the comments and reads the top few out. |
| "do a comment" | Asks "What should I comment?", puts the cursor in the comment box, types your words, and asks before posting. |
| "message Amma on WhatsApp: I'm on the way" | Finds the chat by name in the WhatsApp app (no number needed) and asks before sending. If several chats match, it asks which. |
| "... on WhatsApp in Chrome" | Same, in WhatsApp Web in that browser (it must be logged in there once). |
| "what did Ravi say on WhatsApp?" | Opens the chat and reads the latest messages. |

Works on YouTube, Instagram, Facebook, X, LinkedIn, Reddit and other sites that name their buttons
for screen readers (`app/tools/uia.py`, Windows UI Automation). WhatsApp is controlled only while it is
the window in front: if you click somewhere else meanwhile, it stops and types nothing.

## Jobs: search, sign up, log in and apply

All in the assistant's own browser window (it keeps its own saved logins: log in or sign up once per site).

| Say | What happens |
|---|---|
| "find Python developer jobs for freshers on Naukri in Hyderabad" | Searches the site and reads out the top jobs, then asks which one. Naukri, LinkedIn and Indeed. |
| "log in to Naukri" / "sign up on LinkedIn" | Opens the page and fills your saved email, name and phone. You type the password or OTP in that window, then say "done". "Continue with Google" works too. |
| "apply for the first one" / "apply for the Acme data analyst job" | Opens it, asks before pressing Apply, then fills each page from your saved details: resume upload, dropdowns, radio buttons, checkboxes, question boxes. It asks you for anything it doesn't know (notice period, expected salary) and offers to remember it. Before "Submit application" it asks again. |
| "my resume is in Documents, Jai_Resume.pdf" | Saves the resume's place for every application. |

It never guesses an answer, never types passwords, OTPs or card details, and applies one job at a time
with your yes for each. There is no "apply to everything" mode on purpose: job sites ban accounts that
apply by bot.

## Desktop app extras

```bash
python -m app.desktop --widget            # floating always-on-top status window
python -m app.desktop --no-offline        # turn off the offline fallback
```

- **Widget** (`app/desktop/widget.py`): shows what it heard, each tool as it runs, and its reply. You can
  drag it anywhere, and × hides it.
- **Offline fallback** (`app/desktop/offline.py`, on by default): if Gemini can't be reached (no internet,
  outage, quota), basic commands still work without the AI. These are open/switch apps, open websites (also "YouTube in
  Brave"), volume and brightness (numbers or words, "brighter", "full volume"), mute, pause / next / previous
  song, copy / paste / undo / save, lock, screenshot, Bluetooth, Wi-Fi on, the time and date, "remind me
  in/at ...", notes and to-dos, battery, and "stop listening". The plainest of these (volume, media keys,
  battery, the time...) also run at once when online, without waiting for the AI, in English, Telugu or Hindi. A command has to be the whole sentence, so "what's the time in London"
  waits for the AI instead of getting the local time.
  Risky commands never run offline.
- **Said any other way** (`app/desktop/offline_brain.py`, `OFFLINE_BRAIN=off` switches it off): simple commands are
  understood by rules on the laptop, in English, Telugu, Hindi and mixed. The plainest (apps, websites, volume,
  brightness, alarms, reminders, notes...) always run at once, without waiting for Gemini: about 0.4 s instead of 4. The
  rest do offline, and for two minutes after Gemini failed or was slow: "remind me in half an hour to call amma", "सुबह छह बजे का alarm set कर दो", "YouTube open చెయ్యి".
  Nothing to download, about 1 ms. Anything unsure is left to Gemini. Never done from here: sending, closing apps,
  deleting, Wi-Fi off, sleep, restart, shut down, or several things at once. With no internet no message is sent, not
  even after a "yes". The test sentences and scores: [brain/README.md](../brain/README.md).
- **A chat with no online AI** (`app/desktop/offline_chat.py`, `OFFLINE_CHAT=off` switches it off): "how are you",
  "బాగున్నావా", "कैसे हो" get a short answer from Gemma 3 1B on the laptop, in about 2-3 s. Downloaded once (0.8 GB into
  `~/.ai-agent/models`); about 1 GB of memory while used, given back after 5 quiet minutes. It only talks: it never
  gets a request to do something, and a reply that claims or offers to do something isn't said. It can be wrong about facts.
- **When Gemini can't answer but there is internet** (today's free limit, an outage): the request goes to the free
  providers with a key in `.env` (`GROQ_API_KEY`, ...; `app/agents/backup_llm.py`). Groq refuses most VPNs. It is made
  small first (`app/agents/compact.py`: short prompt, only the tools the words point to, the last 6 messages): about 500
  tokens instead of 5,000. A model it wouldn't fit this minute is skipped without a call.
- **Nothing is claimed that didn't happen** (`app/agents/honesty.py`): a reply like "Switched tabs" or "Running
  diagnostics" with no tool behind it is replaced by "I didn't do that, sir". A request no AI could do gets "I couldn't
  do that right now". While a "Send this?" waits, half-heard words are never taken as the message.
- **With no internet at all**: Jarvis still talks, in Windows' own voice (English; `app/voice/windows_voice.py`),
  and it can still hear you once offline listening is set up (`app/voice/offline_stt.py`, Vosk on the laptop,
  40-60 MB a language): `pip install vosk`, then unzip a small model from alphacephei.com/vosk/models into
  `~/.ai-agent/vosk/en` (Indian English: `vosk-model-small-en-in-0.4`; Telugu `vosk-model-small-te-0.42` into
  `.../vosk/te`; Hindi `vosk-model-small-hi-0.22` into `.../vosk/hi`). In auto language mode every installed
  language listens at once and the one whose words are an offline command wins; Telugu and Hindi listen only
  for the words of their offline commands (volume, mute, pause, next/previous song, go back, reload, battery,
  scroll, stop listening): 11/11 Telugu and 10/10 Hindi spoken commands heard right in testing. Deepgram is
  still used whenever it can be reached; it's much more accurate.
- **Locked laptop**: while Windows is locked, a voice command can only do harmless things (volume, media,
  the time, weather, reminders, battery). Anything that opens, types, sends or reads your files waits until you unlock.

## "Call me when it's done" (`app/tools/when_done.py`)

Say or text it to Jarvis; when the job ends you get a Telegram message and a phone call in Telugu
(`CALL_LANGUAGE`) that reads out what happened. Add "just message me" for Telegram only.

| Say | Tool | Done when |
|---|---|---|
| "call me when the download is done" | `call_me_when_download_done` | nothing in Downloads is still `.crdownload` / `.part` and the newest file hasn't changed for 10 s |
| "call me when Blender is done" | `call_me_when_program_done` | that program's process has exited |
| "run python train.py in my project folder and call me when it's done" | `run_and_call_me` (asks first) | the command exits; you hear success, or the exit code and its last line |

"What are you watching?" lists them; "stop watching the download" stops one (a running command is
stopped too). Watches live inside Jarvis: if Jarvis is closed they stop. Each gives up after 12 hours.

## Not done yet

- Reading WhatsApp and SMS aloud (no personal WhatsApp API; SMS goes through Nithin's Communication agent).
