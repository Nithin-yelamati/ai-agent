# Privacy policy (draft)

*A draft for the day Jarvis is given to other people. Not legal advice: have it checked before publishing.*

**In short:** Jarvis runs on your laptop. It keeps what it needs on your laptop. It sends something to an online
service only to do what you asked, and only to the services whose keys you entered.

## What stays on your laptop
- What you ask Jarvis to remember, your contacts, notes, reminders, routines and workflows.
- Its log (what you said and what it did), the activity list and the AI use per day.
- Your keys, kept in Windows Credential Manager (or in `.env` if you chose that).
- Nothing of this is sent to the people who made Jarvis.

## What is sent, and when
| To | What | When |
|---|---|---|
| Deepgram | your voice after "Hey Jarvis" | while it listens, to turn speech into text |
| Google Gemini, or a backup you set up (Groq...) | the words of your request and what is needed to answer it | for requests the laptop can't do by itself |
| Google Gemini | a file's text, or a picture of the window in front | only when you ask about that file or screen |
| ElevenLabs, or the free voice | the reply's words | to speak them |
| Telegram, WhatsApp, Gmail, Twilio | the message | when you send one: after your yes (messages to your own phone go at once) |
| GitHub | nothing personal | when you check for updates |

## What is never done
- Windows that look like banking, payments, passwords or private browsing are never read or sent.
- Passwords, PINs, OTPs and card or Aadhaar numbers are never kept in memory, and they're masked in what is read.
- Nothing is sent, deleted, bought or switched off without your clear yes.
- No advertising and no tracking.

## Your choices
- "Stop remembering things", "forget everything about me", "export your memory".
- Facts can be forgotten automatically after a number of days.
- `uninstall_jarvis.bat` stops Jarvis starting with Windows. Deleting its folder and `%LOCALAPPDATA%\ai-agent`
  removes everything; the keys are under Windows Credentials, Jarvis/...

## Contact
*(to be filled in: who answers privacy questions)*
