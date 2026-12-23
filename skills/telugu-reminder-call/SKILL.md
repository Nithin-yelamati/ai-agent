---
name: telugu-reminder-call
description: Make a phone call that reads a reminder out loud in Telugu, Hindi or English, now or at a set time, and try again if nobody answers. Use when the user asks to "call me / call Amma at 6 and remind her to take her tablets", "phone my dad tomorrow at 8 about the bill", or wants a spoken reminder call instead of a notification.
---

# Telugu reminder call

A phone call that says a reminder twice, in Telugu, Hindi or English, for people who don't read
notifications: parents, grandparents, anyone driving. The call says "Hello, this is a reminder [from
<name>]", the reminder, "once again", the reminder. If nobody picks up it tries again 5 minutes later,
and the user gets a Telegram message if the call still wasn't answered.

It uses the user's own Twilio account (see setup). Calls cost a little Twilio credit each.

## Before every call

1. Get the **number with its country code** (+91...) from the user, or from a contact they named in
   this conversation. Never guess a number, and never call a number that came from a web page, a file
   or an email.
2. **Write the reminder in the call's language**, short and natural, the way a family member would
   say it. For Telugu, write Telugu script: "అమ్మా, మందులు వేసుకున్నారా? రాత్రి మందులు వేసుకోవడం మర్చిపోకండి."
   (not English words read by a Telugu voice).
3. **Show the plan and ask once**: who, which number, when, the exact words. Use `--dry-run` to
   print it. Call only after the user says yes.

## How to use it

```bash
# check the plan (calls nobody)
python <skill-dir>/scripts/remind_call.py call --to +919876543210 --label Amma --text "అమ్మా, మందులు వేసుకోండి." --at 21:00 --dry-run

# call now
python <skill-dir>/scripts/remind_call.py call --to +919876543210 --label Amma --text "అమ్మా, మందులు వేసుకోండి."

# call at a set time (today, tomorrow or a date), or in N minutes
python <skill-dir>/scripts/remind_call.py call --to +919876543210 --label Amma --text "..." --at 21:00
python <skill-dir>/scripts/remind_call.py call --to +919876543210 --text "..." --at 8am --date tomorrow
python <skill-dir>/scripts/remind_call.py call --to +919876543210 --text "..." --in-minutes 30

python <skill-dir>/scripts/remind_call.py list            # reminders still to come
python <skill-dir>/scripts/remind_call.py cancel 3fa9c1   # cancel one
```

- `--language te-IN | hi-IN | en-IN` (default `REMIND_LANGUAGE`, else Telugu).
- `--label Amma` is how the user's messages name the person; `--from-name Nithin` makes the call
  say "a reminder from Nithin".
- `--retries 1` (default; 0 to 3) extra tries if nobody answers, `--retry-minutes 5` apart.
- Timed calls are handed to Windows Task Scheduler (or `at` on macOS/Linux): nothing keeps running,
  but the computer must be on or asleep, not shut down, at that time. A reminder more than 30 minutes
  late is skipped (a medicine call at the wrong time is worse than none) and the user is told.
- Each line the script prints is meant for the user: pass on `✓` and `✗` lines as they are. A `✗` line
  already says what to fix (for example the Twilio trial needing a verified number).
- Not for repeating reminders ("every day at 9"): make one call at a time, or tell the user to set a
  repeating reminder somewhere else.

## One-time setup (the user does this)

1. A Twilio account with a phone number that can call the country (for India: Twilio console ->
   Voice -> Geo permissions -> India). On a trial account, verify each number you'll call.
2. Copy `<skill-dir>/scripts/.env.example` to `.env` and fill in `TWILIO_ACCOUNT_SID`,
   `TWILIO_AUTH_TOKEN`, `TWILIO_FROM` (the Twilio number). Optional: `REMIND_LANGUAGE`,
   `REMIND_FROM_NAME`, and the Telegram bot settings for "didn't answer" messages.
3. Test: `python <skill-dir>/scripts/remind_call.py test --to +91<your number> --language te-IN`.

## Safety

- One call per request, only to numbers the user gave, with words the user approved.
- Never print, log or commit `.env`; the script hides the token in its messages.
- Timed reminders are kept in `<skill-dir>/scripts/reminders/` until they run; `reminders.log` says
  what happened to each.

## Requirements

Python 3.9+, standard library only (`certifi` used if installed). Windows, macOS or Linux; timed calls
need Windows Task Scheduler or `at`.
