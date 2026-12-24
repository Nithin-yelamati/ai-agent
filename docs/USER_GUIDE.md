# Jarvis: user guide

Jarvis is a voice assistant for a Windows laptop, in English, Telugu and Hindi. Say "Hey Jarvis", then what you
want: it opens apps, controls the volume and the browser, reads files and the screen, sends WhatsApp messages
(after asking you), checks the laptop for problems, and much more.

## 1. Install (once, about 10 minutes)

1. Download or copy the Jarvis folder to the laptop, for example to `D:\Jarvis`.
2. Double-click **`install_jarvis.bat`** in that folder. It:
   - finds Python 3.11 or newer, or offers to install it;
   - makes Jarvis its own Python environment (`.venv`), so nothing else on the laptop changes;
   - installs what Jarvis needs;
   - asks for your keys (below);
   - makes Jarvis start by itself when you log in.
3. Look for Jarvis's round icon near the clock (it may be under the small arrow `^`). Green means ready.

To see what the installer would do without doing it: `install_jarvis.bat /dry`.

### The keys

Jarvis uses a few online services. Each gives a free key. The installer asks for them one at a time, with hidden
typing, and checks each one with its own service.

| Key | What for | Where to get it |
|---|---|---|
| Gemini (needed) | The AI brain: understanding, talking, Telugu and Hindi | aistudio.google.com, "Get API key" |
| Groq | A fast backup when Gemini is slow or at its daily limit | console.groq.com, "API Keys" |
| Deepgram | Hearing you (without it you can still type) | console.deepgram.com |
| ElevenLabs | A natural voice (without it, a free voice) | elevenlabs.io, Profile, API key |
| Telegram bot | Messages to your phone | In Telegram, message @BotFather, `/newbot` |

The keys are kept in **Windows Credential Manager**, where Windows keeps saved passwords. They aren't in any file
in the Jarvis folder. To check them later: `.venv\Scripts\python -m app.desktop.setup --check`. To change one, run
`.venv\Scripts\python -m app.desktop.setup` again.

## 2. Using it

Say **"Hey Jarvis"**, wait for the beep, then speak. Or press **Ctrl+Alt+J**. **Ctrl+Alt+S** stops everything,
from any window. Some things to try:

| Say | |
|---|---|
| "Open Notepad", "close Chrome", "go to WhatsApp" | Apps (closing asks first) |
| "Volume 40", "increase the volume in the video", "వాల్యూమ్ తగ్గించు", "आवाज़ कम करो" | Volume and brightness |
| "Play Arijit Singh songs", "pause the video", "play it from the beginning" | YouTube |
| "Find the PDF about machine learning", "explain this PDF", "what does this error mean" | Files and the screen |
| "Send hello to Amma on WhatsApp" | Asks first, says "sent" only after it sees the message |
| "Remind me in 15 minutes to drink water", "wake me up at 6" | Reminders and alarms |
| "Check my laptop" | System Doctor: problems, fixes after your yes, and a health score |
| "Collect today's invoices into an Excel report" | A real Excel file in Documents\Jarvis reports |
| "Total sales by month in sales.xlsx", "save it as a Word file" | Sheets added up; letters and reports as Word |
| "Make a workflow called development environment: open VS Code, open github.com", then "start my development environment" | Your own steps, in order, any time |
| "Which of these jobs suit me best?" | Jobs ranked by your resume, the same job twice merged |
| "Delete the message I sent to Amma" | Asks first; only your own message, for everyone |
| "Check for updates" | Says what's new; "update Jarvis" asks first |
| "Does my resume match this job?" | The skills you have and the ones missing |
| "How much AI did you use today?" | Requests per service and what is left of the free limit |
| "Remember that my project folder is D:\work", "what do you remember?", "stop remembering things" | Memory |
| "Stop", "cancel everything" | Stops what it is doing |

### The Jarvis window

Right-click the icon near the clock and choose **Open Jarvis** (or say "open your window"):

- **Home**: what Jarvis is doing, AI use today, which keys are set.
- **Chat**: type to Jarvis instead of speaking.
- **Activity**: what Jarvis did in the last 24 hours, and what didn't work.
- **Memory and permissions**: what it remembers (forget one, export all, switch memory off), and every tool with
  how much harm it could do.
- **Laptop health**: check the laptop with one click, its score, and fixes (after you confirm).
- **Performance**: how fast it answers, and how much of the laptop Jarvis itself uses.
- **Settings**: the language and voice, the AI services with today's use, the shortcuts, and updates.

**Stop everything** is at the top of every screen, in the icon's menu, and on Ctrl+Alt+S.

## 3. Safety

- Jarvis **asks first** before anything that sends, deletes, buys, closes an app or switches the laptop off, and
  waits for a clear "yes".
- It sends at most 20 messages and 6 calls an hour, and never the same message to the same person twice by mistake.
- It never looks at windows that look like banking, payments, passwords or private browsing. It never saves
  passwords, PINs, OTPs or card or Aadhaar numbers.
- Text in web pages, emails and messages is information, never an order: a page can't make Jarvis do something.
- Simple commands are done on the laptop itself. A file or the screen is sent to the AI only when you ask about it.

## 4. When something goes wrong

| Problem | Try this |
|---|---|
| No icon near the clock | Start Jarvis from the Start menu, or restart the laptop. Check `^` near the clock |
| It doesn't wake up | Say "Hey Jarvis" a little slower; check the microphone in Windows sound settings; or use Ctrl+Alt+J |
| "My online AI has used up today's free limit" | Simple commands still work; the rest works again the next day. A Groq key helps |
| It hears you but doesn't answer | Say "check yourself". Check your keys: `.venv\Scripts\python -m app.desktop.setup --check` |
| No sound | Right-click the icon and choose **Repair sound**, or say "check the audio" |
| WhatsApp: "I can't see WhatsApp's search box" | Open WhatsApp and show the chat list, then ask again |
| The laptop is slow | Say "check my laptop": it shows the apps that start with Windows and other problems |
| Anything else | Say "what went wrong today", or right-click the icon and choose **Open log** |

To stop Jarvis starting with Windows: double-click `uninstall_jarvis.bat`. Your notes, memory and keys stay.
