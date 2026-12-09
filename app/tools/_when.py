"""Turn spoken times into datetimes (Jai Surya). Shared by reminders and the calendar.

Agents don't know today's date, so tools take simple parts and we do the date maths:
    time "17:00" / "5 pm" / "5:30pm",  day "" / "today" / "tomorrow" / "friday" / "2026-12-24",
    or in_minutes 15.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


class WhenError(ValueError):
    """The time or day couldn't be understood; the message is safe to show the LLM."""


def parse_time(text: str) -> tuple[int, int]:
    t = re.sub(r"\b([ap])\.?m\.?", r"\1m", text.strip().lower())  # "6.30 a.m." -> "6.30 am"
    t = t.replace(".", ":")
    t = re.sub(r"\s*o'?\s?clock\b", "", t)  # "7 o'clock"
    # "7 in the morning", "5 in the evening", "9 at night"
    t = re.sub(r"\s*(?:in the morning|morning)$", " am", t)
    t = re.sub(r"\s*(?:in the (?:afternoon|evening)|afternoon|evening|at night|tonight|night)$", " pm", t)
    t = t.strip()
    t = re.sub(r"^(\d{1,2})(\d{2})(?=\s*(?:am|pm)?$)", r"\1:\2", t)  # "1730" -> "17:30"
    # "half past 5", "quarter past 7 pm", "quarter to 6"
    past = re.fullmatch(r"(half|quarter) past (\d{1,2})(\s*(?:am|pm))?", t)
    if past:
        t = f"{past.group(2)}:{30 if past.group(1) == 'half' else 15}{past.group(3) or ''}"
    to = re.fullmatch(r"quarter to (\d{1,2})(\s*(?:am|pm))?", t)
    if to:
        hour = int(to.group(1)) - 1 or 12
        t = f"{hour}:45{to.group(2) or ''}"
    if t in ("noon", "midday"):
        return 12, 0
    if t == "midnight":
        return 0, 0
    m = re.fullmatch(r"(\d{1,2})(?:[:h ](\d{2}))?\s*(am|pm)?", t)
    if not m:
        raise WhenError(f"I couldn't understand the time {text!r}; use HH:MM like 17:30.")
    hour, minute, half = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if half == "pm" and hour < 12:
        hour += 12
    elif half == "am" and hour == 12:
        hour = 0
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise WhenError(f"{text!r} isn't a valid time.")
    return hour, minute


MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
          "october", "november", "december"]


def _month(word: str) -> int | None:
    word = word.rstrip(".")
    for i, name in enumerate(MONTHS, start=1):
        if len(word) >= 3 and name.startswith(word):  # "dec", "sept", "december"
            return i
    return None


def _spoken_date(d: str, today: date) -> date | None:
    """'24 december', 'december 24th', 'the 15th' (this month, or next if it's gone) -> the next such day."""
    d = re.sub(r"^(?:on )?(?:the )?", "", d)
    d = re.sub(r"(\d{1,2})(?:st|nd|rd|th)\b", r"\1", d).replace(",", "").replace(" of ", " ")
    m = re.fullmatch(r"(\d{1,2}) ([a-z.]+)(?: (\d{4}))?|([a-z.]+) (\d{1,2})(?: (\d{4}))?|(\d{1,2})", d)
    if not m:
        return None
    if m.group(7):  # just a day number
        day, month, year = int(m.group(7)), today.month, today.year
        if day < today.day:
            month, year = (1, year + 1) if month == 12 else (month + 1, year)
    else:
        day = int(m.group(1) or m.group(5))
        month = _month(m.group(2) or m.group(4))
        year = int(m.group(3) or m.group(6) or today.year)
        if month is None:
            return None
    try:
        when = date(year, month, day)
    except ValueError:
        raise WhenError(f"{d!r} isn't a real date.") from None
    if when < today and not (m.group(3) or m.group(6)):
        when = when.replace(year=when.year + 1)  # "5 january" said in December = next year
    return when


def parse_day(text: str, today: date) -> date | None:
    """None = no day given."""
    d = text.strip().lower()
    if not d:
        return None
    if d == "today":
        return today
    if d == "tomorrow":
        return today + timedelta(days=1)
    if d == "day after tomorrow":
        return today + timedelta(days=2)
    d = d.removeprefix("next ").removeprefix("this ")
    if d in WEEKDAYS:
        ahead = (WEEKDAYS.index(d) - today.weekday()) % 7
        return today + timedelta(days=ahead or 7)  # "friday" said on a Friday = next week
    spoken_date = _spoken_date(d, today)
    if spoken_date:
        return spoken_date
    try:
        return date.fromisoformat(d)
    except ValueError:
        raise WhenError(f"I couldn't understand the day {text!r}; use today, tomorrow, a weekday "
                        "or YYYY-MM-DD.") from None


def resolve(time: str = "", day: str = "", in_minutes: float = 0, *, now: datetime) -> datetime:
    """The next matching moment after `now` (local time, no timezone)."""
    if in_minutes:
        if in_minutes < 0:
            raise WhenError("in_minutes must be positive.")
        return (now + timedelta(minutes=in_minutes)).replace(microsecond=0)
    if not time:
        raise WhenError("Say when: a time like 17:30, or in_minutes.")
    hour, minute = parse_time(time)
    chosen = parse_day(day, now.date())
    when = datetime.combine(chosen or now.date(), datetime.min.time()).replace(hour=hour, minute=minute)
    if when <= now:
        if chosen is not None:
            raise WhenError(f"{when:%A %d %B %H:%M} is already in the past.")
        when += timedelta(days=1)  # "at 7" said at 9 pm = tomorrow at 7
    return when


def spoken(when: datetime, now: datetime) -> str:
    """'today at 17:30', 'tomorrow at 07:00', 'Friday 4 December at 09:00'."""
    days = (when.date() - now.date()).days
    clock = f"{when:%H:%M}"
    if days == 0:
        return f"today at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    return f"{when:%A} {when.day} {when:%B} at {clock}"
