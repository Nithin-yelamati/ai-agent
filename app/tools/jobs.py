"""Job sites (Jai Surya): search Naukri, LinkedIn and Indeed for a role, and open their login or
sign-up pages, in the assistant's own browser window (app/tools/forms.py).

Applying is the form tools, one job at a time on the owner's word: read_page, click_on_page the
job, press_on_page "Apply" (asked first), fill_form from the saved details (resume upload,
checkboxes, questions), click_on_page "Next", and press_on_page "Submit" (asked first).

Logging in: the window keeps its own saved profile, so the owner logs in (or signs up) once per
site and stays logged in. Passwords and OTPs are always typed by the owner in that window.
There is deliberately no "apply to everything" loop: job sites ban accounts that apply by bot.

History: every Apply / Submit pressed on a job page is kept (<data dir>/applied_jobs.json), so "which
jobs did I apply to?" has an answer, and opening a job applied to before says so before applying again.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode, urlparse

from app.agents.base import Tool, params
from app.tools import forms
from app.tools._shell import JsonStore

APPLIED = JsonStore("applied_jobs.json", {"jobs": []})
MAX_APPLIED = 500
APPLY_BUTTON = re.compile(r"\b(easy apply|apply|submit( (your )?application)?|send application)\b", re.I)

SITES = {
    "naukri": {"home": "https://www.naukri.com", "login": "https://www.naukri.com/nlogin/login",
               "signup": "https://www.naukri.com/registration/createAccount"},
    "linkedin": {"home": "https://www.linkedin.com/jobs", "login": "https://www.linkedin.com/login",
                 "signup": "https://www.linkedin.com/signup"},
    "indeed": {"home": "https://in.indeed.com", "login": "https://secure.indeed.com/auth",
               "signup": "https://secure.indeed.com/auth"},
}
_ALIASES = {"naukri.com": "naukri", "naukari": "naukri", "naukiri": "naukri", "naukro": "naukri",
            "linked in": "linkedin", "linkdin": "linkedin", "linkedin jobs": "linkedin", "indeed.com": "indeed"}
FRESHER = re.compile(r"\b(fresher|freshers|entry level|entry-level|graduate|no experience|0 years?)\b", re.I)


def site_key(site: str) -> str | None:
    s = re.sub(r"\s+", " ", (site or "").strip().lower())
    s = _ALIASES.get(s, s)
    return s if s in SITES else None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def search_url(site: str, role: str, location: str = "", years: int | None = None) -> str:
    """The site's own search page for a role. years=0 means freshers / entry level."""
    role = FRESHER.sub("", role).strip() or role.strip()
    if site == "naukri":
        path = _slug(role) + "-jobs" + (f"-in-{_slug(location)}" if location.strip() else "")
        return f"https://www.naukri.com/{path}" + (f"?experience={years}" if years is not None else "")
    if site == "linkedin":
        query = {"keywords": role}
        if location.strip():
            query["location"] = location.strip()
        if years is not None and years <= 1:
            query["f_E"] = "1,2"  # internship + entry level
        return "https://www.linkedin.com/jobs/search/?" + urlencode(query, quote_via=quote)
    query = {"q": (role + " fresher") if years == 0 else role}
    if location.strip():
        query["l"] = location.strip()
    return "https://in.indeed.com/jobs?" + urlencode(query, quote_via=quote)


def _unknown(site: str) -> dict:
    return {"error": f"I know Naukri, LinkedIn and Indeed, not {site!r}. For another site, open_form_page "
                     "with its address."}


async def search_jobs(role: str, site: str = "naukri", location: str = "", experience: str = "") -> dict:
    key = site_key(site)
    if key is None:
        return _unknown(site)
    if not (role or "").strip():
        return {"error": "Which job? Say the role, e.g. 'Python developer'."}
    said = f"{role} {experience}"
    years: int | None = None
    if FRESHER.search(said):
        years = 0
    elif m := re.search(r"(\d{1,2})", experience or ""):
        years = int(m[1])
    url = search_url(key, role, location, years)

    async def go():
        async with forms.BROWSER._lock:
            await forms.BROWSER.open(url)
            out = forms.page_for_llm(await forms.BROWSER.read_page())
        out["searched"] = {"site": key, "role": role, "location": location, "experience": years}
        return out

    return await forms._guard(go())


async def open_job_site(site: str, page: str = "login") -> dict:
    """The site's login or sign-up page; says when the window is already logged in."""
    key = site_key(site)
    if key is None:
        return _unknown(site)
    which = {"log in": "login", "sign in": "login", "register": "signup", "sign up": "signup",
             "create account": "signup"}.get((page or "").strip().lower(), (page or "login").strip().lower())
    if which not in SITES[key]:
        which = "login"
    url = SITES[key][which]

    async def go():
        async with forms.BROWSER._lock:
            tab = await forms.BROWSER.open(url)
            info = await forms.BROWSER.read_page()
            fields = forms.for_llm(await forms.BROWSER.scan())
        landed = tab.url.lower()
        out = {"site": key, "page": which, "url": tab.url, "fields": fields["fields"],
               "clickable": forms.page_for_llm(info)["clickable"]}
        if which == "login" and not re.search(r"login|signin|sign-in|auth|checkpoint", landed):
            out["already_logged_in"] = True  # the site sent us on to the feed or home page
        return out

    return await forms._guard(go())


def job_key(url: str) -> str:
    """The same job whatever tracking query its link carries: host + path."""
    p = urlparse(url or "")
    return (p.netloc.lower().removeprefix("www.") + p.path.rstrip("/").lower()) if p.netloc else ""


def is_job_page(url: str) -> bool:
    p = urlparse(url or "")
    host = p.netloc.lower()
    return any(k in host for k in ("naukri", "linkedin", "indeed")) or "job" in (host + p.path.lower())


def note_application(job: str, url: str, button: str, now: datetime | None = None) -> None:
    """Called by press_on_page after it pressed Apply / Submit on a job page."""
    key = job_key(url)
    if not key or not APPLY_BUTTON.search(button or ""):
        return
    data = APPLIED.load()
    jobs = [j for j in data.get("jobs", []) if j.get("key") != key]
    old = next((j for j in data.get("jobs", []) if j.get("key") == key), {})
    jobs.append({"key": key, "job": old.get("job") or (job or "").strip()[:120], "url": url.split("?")[0],
                 "pressed": button.strip()[:40], "when": (now or datetime.now()).isoformat(timespec="minutes")})
    data["jobs"] = jobs[-MAX_APPLIED:]
    APPLIED.save(data)


def applied_before(url: str) -> dict | None:
    key = job_key(url)
    return next((j for j in APPLIED.load().get("jobs", []) if key and j.get("key") == key), None)


async def list_applied_jobs(days: int = 30) -> dict:
    since = datetime.now() - timedelta(days=max(1, int(days or 30)))
    jobs = [j for j in APPLIED.load().get("jobs", []) if j.get("when", "") >= since.isoformat(timespec="minutes")]
    if not jobs:
        return {"jobs": [], "note": f"No applications in the last {days} days (only ones I pressed Apply for)."}
    return {"jobs": [{"job": j["job"], "site": urlparse(j["url"]).netloc.removeprefix("www."),
                      "when": j["when"].replace("T", " "), "pressed": j["pressed"]} for j in reversed(jobs)][:20],
            "total": len(jobs)}


def get_tools() -> list[Tool]:
    return [
        Tool("list_applied_jobs", "The jobs the assistant pressed Apply / Submit for, newest first ('which jobs did "
             "I apply to this week?').", params([], days={"type": "integer", "description": "how far back; 30"}),
             list_applied_jobs),
        Tool("search_jobs",
             "Search Naukri, LinkedIn or Indeed for jobs in the assistant's browser window and return the list "
             "of jobs on the page (titles to click_on_page). experience: 'fresher' or years like '2'.",
             params(["role"], role={"type": "string", "description": "e.g. 'Python developer', 'data analyst'"},
                    site={"type": "string", "enum": list(SITES)},
                    location={"type": "string", "description": "city, if the owner said one"},
                    experience={"type": "string", "description": "'fresher', or years of experience"}),
             search_jobs, timeout=60),
        Tool("open_job_site",
             "Open Naukri's, LinkedIn's or Indeed's login or sign-up page in the assistant's browser window, with "
             "its form fields. Says already_logged_in when it is.",
             params(["site"], site={"type": "string", "enum": list(SITES)},
                    page={"type": "string", "enum": ["login", "signup", "home"]}),
             open_job_site, timeout=60),
    ]
