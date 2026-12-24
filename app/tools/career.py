# ruff: noqa: E501  (the table of skills)
"""How well the owner's resume fits a job, worked out on the laptop (Jai Surya).

    "how well does my resume match this job?"        -> match_resume_to_job(job=<the job text, e.g. from read_page>)
    "what skills am I missing for this role?"        -> the same: `missing` lists them
    "write a cover letter for it"                    -> the AI writes it from `matched`, save_document keeps it as Word
    "which of these jobs suit me best"               -> rank_jobs: the same job twice merged, applied ones marked

The resume is the newest file called resume or CV (PDF, Word, text) in Documents, Downloads or Desktop, or the one the
owner names. Its text is read here and compared with the job's by a list of skills: nothing is sent anywhere by this
tool, and nothing is applied for or sent; applying stays with the job tools, which ask first.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from app.agents.base import Tool, params

# Skills looked for, with the other ways they're written. Kept to words that mean one thing in a job post.
SKILLS: dict[str, str] = {
    "Python": r"python", "Java": r"\bjava\b(?!script)", "JavaScript": r"javascript|\bjs\b", "TypeScript": r"typescript",
    "C++": r"c\+\+|\bcpp\b", "C#": r"c#|\.net\b|dotnet", "C": r"\bc\b(?![+#])(?: programming| language)",
    "Go": r"\bgolang\b|\bgo\b(?= developer| language| programming)", "Rust": r"\brust\b", "Kotlin": r"kotlin",
    "Swift": r"\bswift\b", "PHP": r"\bphp\b", "Ruby": r"\bruby\b", "R": r"\br\b(?= programming| language| studio)",
    "SQL": r"\bsql\b|mysql|postgres|postgresql|sqlite|oracle db", "NoSQL": r"nosql|mongodb|mongo\b|cassandra|dynamodb",
    "HTML": r"\bhtml5?\b", "CSS": r"\bcss3?\b|tailwind|bootstrap", "React": r"\breact(?:\.js|js)?\b",
    "Angular": r"angular", "Vue": r"\bvue(?:\.js|js)?\b", "Node.js": r"node(?:\.js|js)?\b", "Django": r"django",
    "Flask": r"\bflask\b", "FastAPI": r"fastapi", "Spring": r"spring boot|\bspring\b", "REST APIs": r"\brest(?:ful)?\b|\bapis?\b",
    "GraphQL": r"graphql", "Git": r"\bgit\b|github|gitlab", "Docker": r"docker|container", "Kubernetes": r"kubernetes|\bk8s\b",
    "AWS": r"\baws\b|amazon web services", "Azure": r"\bazure\b", "GCP": r"\bgcp\b|google cloud|firebase",
    "Linux": r"linux|unix|bash|shell scripting", "CI/CD": r"ci/cd|ci cd|jenkins|github actions|continuous integration",
    "Machine learning": r"machine learning|\bml\b", "Deep learning": r"deep learning|neural network",
    "TensorFlow": r"tensorflow|keras", "PyTorch": r"pytorch", "scikit-learn": r"scikit|sklearn",
    "NLP": r"\bnlp\b|natural language", "Computer vision": r"computer vision|opencv|image processing",
    "LLMs": r"\bllms?\b|large language model|generative ai|gen ?ai|prompt engineering|langchain|rag\b",
    "Data analysis": r"data analy[sz]|pandas|numpy", "Data visualisation": r"visuali[sz]ation|matplotlib|power ?bi|tableau",
    "Excel": r"\bexcel\b|spreadsheets?", "Statistics": r"statistic", "Big data": r"big data|spark|hadoop",
    "Android": r"android", "iOS": r"\bios\b", "Flutter": r"flutter|\bdart\b", "Testing": r"\btesting\b|pytest|junit|selenium|unit tests?",
    "Agile": r"agile|scrum|jira|kanban", "Networking": r"networking|tcp/ip|\bdns\b|routing",
    "Cyber security": r"cyber ?security|penetration|ethical hacking|\bsoc\b", "Embedded": r"embedded|arduino|raspberry|microcontroller",
    "IoT": r"\biot\b|internet of things", "MATLAB": r"matlab", "AutoCAD": r"autocad", "Figma": r"figma|ui/ux|ux design",
    "Communication": r"communication skills?|written and verbal|verbal and written", "Teamwork": r"team ?work|team player|collaborat",
    "Leadership": r"leadership|led a team|team lead", "Problem solving": r"problem[- ]solving|analytical skills",
}
_PATTERNS = {name: re.compile(p, re.I) for name, p in SKILLS.items()}
_YEARS = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years?|yrs?)(?:\s+of)?\s+(?:experience|exp)", re.I)
_RESUME_NAME = re.compile(r"resume|résumé|\bcv\b|curriculum", re.I)
_FORMATS = (".pdf", ".docx", ".txt", ".md")


def skills_in(text: str) -> list[str]:
    return [name for name, pattern in _PATTERNS.items() if pattern.search(text or "")]


def find_resume(named: str = "") -> Path | None:
    from app.tools._shell import known_folder

    if named:
        path = Path(named).expanduser()
        if path.is_file():
            return path
    found = []
    for where in ("documents", "downloads", "desktop"):
        folder = known_folder(where)
        if folder is None:
            continue
        for path in [*folder.glob("*"), *folder.glob("*/*")][:3000]:
            if path.suffix.lower() in _FORMATS and _RESUME_NAME.search(path.stem.replace("_", " ")) and \
                    (not named or named.lower() in path.name.lower()):
                try:
                    found.append((path.stat().st_mtime, path))
                except OSError:
                    continue
    return max(found)[1] if found else None


def compare(resume: str, job: str) -> dict:
    have, want = set(skills_in(resume)), skills_in(job)
    matched = [s for s in want if s in have]
    missing = [s for s in want if s not in have]
    years = [int(y) for y in _YEARS.findall(job or "")]
    out = {"match_percent": round(100 * len(matched) / len(want)) if want else None, "matched": matched,
           "missing": missing, "resume_skills_not_asked": sorted(have - set(want))[:12]}
    if years:
        out["job_asks_years"] = max(years)
    if not want:
        out["note"] = "The job text names none of the skills I know; read the job yourself or give me more of it."
    return out


async def match_resume_to_job(job: str, resume: str = "") -> dict:
    from app.tools import read_files

    if len((job or "").split()) < 8:
        return {"error": "Give me the job's description (read the job page first), not only its title."}
    path = await asyncio.to_thread(find_resume, resume)
    if path is None:
        return {"error": "I couldn't find your resume: name a file, or save one called resume or CV in Documents."}
    if why := read_files.private(path):
        return {"error": why}
    doc = await asyncio.to_thread(read_files.read, path)
    if doc.problem:
        return {"error": doc.problem}
    text = "\n".join(t for _, t in doc.parts)
    return {"resume": path.name, **compare(text, job)}


def _key(job: dict) -> str:
    def plain(t: str) -> str:
        t = re.sub(r"\b(?:pvt|private|ltd|limited|inc|llp|technologies|solutions|india|the)\b", " ", (t or "").lower())
        return " ".join(re.findall(r"[a-z0-9]+", t))
    return f"{plain(job.get('title', ''))}|{plain(job.get('company', ''))}"


def rank(jobs: list[dict], resume_text: str, applied: list[str]) -> dict:
    """The same job posted twice is one; jobs already applied to are marked; the rest by how well they match."""
    seen: dict[str, dict] = {}
    for job in jobs:
        if not isinstance(job, dict) or not (job.get("title") or "").strip():
            continue
        key = _key(job)
        if key in seen:
            seen[key]["also_listed"] = seen[key].get("also_listed", 1) + 1
            continue
        seen[key] = dict(job)
    done = [a.lower() for a in applied]
    ranked = []
    for job in seen.values():
        about = " ".join(str(job.get(k, "")) for k in ("title", "description", "skills"))
        match = compare(resume_text, about) if resume_text else {"match_percent": None, "missing": []}
        entry = {**{k: job[k] for k in ("title", "company", "location", "link") if job.get(k)},
                 "match_percent": match["match_percent"], "missing": match["missing"][:5]}
        if job.get("also_listed"):
            entry["listed_times"] = job["also_listed"]
        if any(job["title"].lower() in a and (not job.get("company") or job["company"].lower() in a) for a in done):
            entry["already_applied"] = True
        ranked.append(entry)
    ranked.sort(key=lambda j: (bool(j.get("already_applied")), -(j["match_percent"] or 0)))
    real = [j for j in jobs if isinstance(j, dict) and (j.get("title") or "").strip()]
    return {"jobs": ranked[:20], "duplicates_merged": len(real) - len(seen)}


async def rank_jobs(jobs: list[dict], resume: str = "") -> dict:
    from app.tools import jobs as job_tools
    from app.tools import read_files

    path = await asyncio.to_thread(find_resume, resume)
    text = ""
    if path is not None and not read_files.private(path):
        doc = await asyncio.to_thread(read_files.read, path)
        text = "" if doc.problem else "\n".join(t for _, t in doc.parts)
    applied = [str(j.get("job", "")) for j in job_tools.APPLIED.load().get("jobs", [])]
    out = rank(jobs or [], text, applied)
    if not text:
        out["note"] = "No resume found, so the jobs aren't ranked by match: save one called resume or CV in Documents."
    return out


def get_tools() -> list[Tool]:
    return [
        Tool("match_resume_to_job",
             "How well the owner's resume fits a job: the skills the job asks for that the resume has, the ones it's "
             "missing, a match percent and the years asked ('does my resume match this job', 'what am I missing for "
             "this role'). Give the job description (read_page first for a job page). Read on the laptop; nothing is "
             "applied for. For a cover letter or a resume tailored to the job, write it from `matched` and the job and keep "
             "it with save_document format=docx (a Word file); never send it unasked.",
             params(["job"], job={"type": "string", "description": "the job description text"},
                    resume={"type": "string", "description": "a resume file name or path; default the newest resume/CV"}),
             match_resume_to_job, timeout=60),
        Tool("rank_jobs",
             "After search_jobs: the jobs found, with the same job posted twice merged, the ones already applied to "
             "marked, and the rest ranked by how well the owner's resume matches ('which of these jobs suit me "
             "best'). Pass each job's title, company, location and any description or skills shown.",
             params(["jobs"], jobs={"type": "array", "items": {"type": "object", "properties": {
                 "title": {"type": "string"}, "company": {"type": "string"}, "location": {"type": "string"},
                 "description": {"type": "string"}, "link": {"type": "string"}}}},
                 resume={"type": "string", "description": "a resume file; default the newest resume/CV"}),
             rank_jobs, timeout=60),
    ]
