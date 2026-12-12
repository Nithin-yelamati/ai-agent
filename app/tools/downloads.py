"""Downloads (Jai Surya): "download it" saves files into the owner's Downloads folder.

- download_file: any direct link (PDF, ZIP, APK, installer, video file, photo...). Small files are
  done before the reply; big ones keep downloading in the background, and a Windows notification
  says when they're done (download_status answers "is it done?").
- download_from_page: clicks the download link on the page in the assistant's own browser window,
  e.g. the PDF ChatGPT just made (app/tools/ai_sites.py).

A link to a web page is not a file: it is refused rather than saving the page's HTML. Videos inside
YouTube, Instagram and other apps aren't saved this way (their terms don't allow it); their own
download buttons, where they have one, work with click_on_screen. Downloaded programs are never run.

Every saved file gets the "Mark of the Web" (a Zone.Identifier stream, like browsers add), so Windows
SmartScreen still warns before a downloaded program runs and Office opens documents in Protected View.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import re
import shutil
from pathlib import Path
from urllib.parse import unquote, urlparse
from xml.sax.saxutils import escape

from app.agents.base import Tool, params
from app.tools import files
from app.tools._shell import home, is_windows, known_folder, new_id, powershell

log = logging.getLogger(__name__)

WAIT_BEFORE_REPLY = 8.0  # small files finish before the reply; big ones carry on in the background
CHUNK = 1 << 16
KEEP_FREE = 500 * 1024 * 1024  # stop a download before it leaves Windows less than this
CHECK_SPACE_EVERY = 64  # chunks (4 MB) between free-space checks
MAX_JOBS = 20
APP_FILES = files.RUNNABLE | {".apk", ".dmg", ".deb", ".rpm"}  # "I won't run it" note for these
_jobs: dict[str, dict] = {}  # id -> {"name", "path", "status", "done_bytes", "total_bytes", "error"}
_tasks: set[asyncio.Task] = set()  # keep running downloads referenced
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DISPOSITION = re.compile(r"""filename\*\s*=\s*[^']*''([^;]+)|filename\s*=\s*"?([^";]+)"?""", re.I)

TOAST = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($env:ARG_XML)
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show(
    [Windows.UI.Notifications.ToastNotification]::new($doc))
"""

# Runs in the page: marks the newest download link (the last one on the page, e.g. in ChatGPT's latest reply).
LINK_JS = r"""
words => {
  const visible = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const fileLike = /\.(pdf|docx?|xlsx?|pptx?|csv|txt|zip|rar|7z|apk|exe|msi|png|jpe?g|gif|mp4|mp3|wav)(\?|#|$)/i;
  const want = (words || '').toLowerCase().split(/\s+/).filter(Boolean);
  const found = [...document.querySelectorAll('a, button, [role=button]')].filter(el => {
    if (!visible(el)) return false;
    const text = ((el.innerText || '') + ' ' + (el.getAttribute('aria-label') || '') + ' ' +
                  (el.getAttribute('href') || '') + ' ' + (el.getAttribute('download') || '')).toLowerCase();
    if (want.length) return want.every(w => text.includes(w));
    const href = el.getAttribute('href') || '';
    return el.hasAttribute('download') || href.startsWith('sandbox:') || fileLike.test(href)
      || /\bdownload\b/.test(text);
  });
  document.querySelectorAll('[data-agent-download]').forEach(el => el.removeAttribute('data-agent-download'));
  if (!found.length) return null;
  const el = found[found.length - 1];
  el.setAttribute('data-agent-download', '1');
  return (el.innerText || el.getAttribute('aria-label') || el.getAttribute('href') || '').trim().slice(0, 80);
}
"""


def mark_from_internet(path: Path, url: str = "") -> bool:
    """Tag a downloaded file as coming from the internet (zone 3), as browsers do. False where the
    drive can't hold it (FAT32 USB stick) or not on Windows; the file is kept either way."""
    if not is_windows():
        return False
    lines = ["[ZoneTransfer]", "ZoneId=3"]
    if url.startswith(("http://", "https://")):
        lines.append(f"HostUrl={url.split('#')[0][:2000]}")
    try:
        with open(f"{path}:Zone.Identifier", "w", encoding="utf-8", newline="\r\n") as stream:
            stream.write("\n".join(lines) + "\n")
        return True
    except OSError:
        log.debug("couldn't mark %s as downloaded", path, exc_info=True)
        return False


def downloads_folder() -> Path:
    return known_folder("downloads") or home() / "Downloads"


def safe_name(name: str) -> str:
    name = _BAD.sub("_", unquote(name or "")).strip().strip(".")
    return name[:150] or "download"


def file_name(url: str, disposition: str = "", content_type: str = "", wanted: str = "") -> str:
    """The name to save as: the one asked for, else the server's, else the link's, plus a fitting extension."""
    server = ""
    if match := _DISPOSITION.search(disposition or ""):
        server = (match.group(1) or match.group(2) or "").strip()
    from_link = Path(urlparse(url).path).name
    name = safe_name(wanted or server or from_link)
    real = Path(safe_name(server or from_link)).suffix
    if not Path(name).suffix:
        kind = (content_type or "").split(";")[0].strip().lower()
        name += real or mimetypes.guess_extension(kind) or ""
    return name


_LOOKS_LIKE = {".pdf": "a PDF", ".doc": "a Word file", ".docx": "a Word file", ".xls": "an Excel file",
               ".xlsx": "an Excel file", ".jpg": "a photo", ".jpeg": "a photo", ".png": "a picture",
               ".mp4": "a video", ".mp3": "a song", ".txt": "a text file", ".zip": "a ZIP file", ".ppt": "slides",
               ".pptx": "slides", ".csv": "a sheet"}


def disguised(name: str) -> str | None:
    """'invoice.pdf.exe' (Windows hides the .exe): what it pretends to be, or None."""
    suffixes = [s.lower() for s in Path(name.rstrip(" .")).suffixes]
    if len(suffixes) >= 2 and suffixes[-1] in APP_FILES and suffixes[-2] in _LOOKS_LIKE:
        return _LOOKS_LIKE[suffixes[-2]]
    return None


def _job_view(job: dict) -> dict:
    out = {"name": job["name"], "status": job["status"]}
    if job["status"] == "downloading" and job.get("total_bytes"):
        out["percent"] = int(100 * job["done_bytes"] / job["total_bytes"])
    if job.get("error"):
        out["error"] = job["error"]
    if pretends := disguised(job["name"]):
        out["warning"] = (f"Careful: {job['name']} looks like {pretends} but is a program, a common trick in scam "
                          "downloads. I won't open it; it's safest to delete it.")
    elif Path(job["name"]).suffix.lower() in APP_FILES:
        out["note"] = "It's an app installer: I won't run it. Open it yourself only if you trust where it came from."
    return out


async def _toast(title: str, body: str) -> None:
    if not is_windows():
        return
    xml = (f"<toast><visual><binding template='ToastGeneric'><text>{escape(title)}</text>"
           f"<text>{escape(body)}</text></binding></visual></toast>")
    try:
        await powershell(TOAST, xml=xml)
    except Exception:  # a missed notice must never break the download
        log.debug("download toast failed", exc_info=True)


async def _save(job: dict, response, client, part: Path, dest: Path) -> None:
    try:
        with part.open("wb") as out:
            chunks = 0
            async for chunk in response.aiter_bytes(CHUNK):
                out.write(chunk)
                job["done_bytes"] += len(chunk)
                chunks += 1
                if chunks % CHECK_SPACE_EVERY == 0 and shutil.disk_usage(part.parent).free < KEEP_FREE:
                    raise OSError("stopped: the disk is almost full")  # many sites send no size up front
                if job["total_bytes"] and job["done_bytes"] > job["total_bytes"] + CHUNK:
                    raise OSError("stopped: the file is bigger than the site said")
        part.replace(dest)
        mark_from_internet(dest, job.get("url", ""))
        job["status"] = "done"
        files._recent["last"] = dest  # "open it" next
        await _toast("Download finished", dest.name)
    except Exception as exc:
        job.update(status="failed", error=str(exc)[:150] or type(exc).__name__)
        part.unlink(missing_ok=True)
        await _toast("Download failed", job["name"])
    finally:
        await response.aclose()
        await client.aclose()


def _remember(job: dict) -> None:
    _jobs[job["id"]] = job
    for old in list(_jobs)[:-MAX_JOBS]:
        if _jobs[old]["status"] != "downloading":
            del _jobs[old]


async def download_file(url: str, name: str = "") -> dict:
    import httpx

    from app.tools.browser import site_url

    link = site_url(url or "")
    if link is None:
        return {"error": f"{url!r} isn't a download link."}
    folder = downloads_folder()
    folder.mkdir(parents=True, exist_ok=True)
    client = httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(30.0, read=120.0),
                               headers={"User-Agent": "Mozilla/5.0"})
    try:
        response = await client.send(client.build_request("GET", link), stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        return {"error": f"I couldn't reach that link: {str(exc)[:120] or type(exc).__name__}"}
    kind = response.headers.get("content-type", "")
    problem = None
    if response.status_code >= 400:
        problem = f"The site said no (error {response.status_code})."
    elif kind.lower().startswith("text/html"):
        problem = ("That link is a web page, not a file. Open it and use the page's own Download button, or give "
                   "me the file's link. Videos inside YouTube, Instagram and similar apps can't be saved this way.")
    total = int(response.headers.get("content-length") or 0)
    if problem is None and total and total > shutil.disk_usage(folder).free:
        problem = "There isn't enough free space in Downloads for that file."
    if problem:
        await response.aclose()
        await client.aclose()
        return {"error": problem}
    dest = files.free_name(folder, file_name(str(response.url), response.headers.get("content-disposition", ""),
                                             kind, name))
    part = dest.with_name(dest.name + ".part")
    job = {"id": new_id(), "name": dest.name, "path": str(dest), "status": "downloading", "done_bytes": 0,
           "total_bytes": total, "error": "", "url": str(response.url)}
    _remember(job)
    task = asyncio.ensure_future(_save(job, response, client, part, dest))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    await asyncio.wait({task}, timeout=WAIT_BEFORE_REPLY)
    out = _job_view(job)
    if job["status"] == "downloading":
        out["note"] = (out.get("note", "") + " It's still downloading into Downloads; a notification will say "
                                             "when it's done.").strip()
    elif job["status"] == "done":
        out["folder"] = folder.name
    return out


async def download_status() -> dict:
    if not _jobs:
        return {"downloads": [], "note": "Nothing downloaded since Jarvis started."}
    return {"downloads": [_job_view(j) for j in list(_jobs.values())[-5:]]}


async def download_from_page(link: str = "") -> dict:
    from app.tools import forms

    async def go():
        async with forms.BROWSER._lock:
            page = await forms.BROWSER.page()
            label = await page.evaluate(LINK_JS, link or "")
            if label is None:
                return {"error": "I don't see a download link on the page in my browser window."
                                 + (f" Nothing matches {link!r}." if link else "")}
            try:
                async with page.expect_download(timeout=60000) as info:
                    await page.locator('[data-agent-download="1"]').first.click()
                download = await info.value
            except Exception:
                return {"error": f"Clicking {label!r} didn't download anything (it may open a page instead)."}
            folder = downloads_folder()
            folder.mkdir(parents=True, exist_ok=True)
            dest = files.free_name(folder, safe_name(download.suggested_filename))
            await download.save_as(str(dest))
            mark_from_internet(dest, download.url)
            files._recent["last"] = dest  # "open it" next
            return {"downloaded": dest.name, "folder": folder.name}

    return await forms._guard(go())


def get_tools() -> list[Tool]:
    return [
        Tool("download_file",
             "Download a file from a link into the owner's Downloads folder: a PDF, ZIP, APK, installer, video or "
             "photo file... Big files keep downloading in the background (a notification says when done). "
             "Links to web pages are refused.",
             params(["url"], url={"type": "string"},
                    name={"type": "string", "description": "optional file name to save as"}),
             download_file, timeout=60),
        Tool("download_status", "How the downloads started by download_file are going ('is it downloaded?').",
             params(), download_status),
        Tool("download_from_page",
             "Click the download link on the page in the assistant's own browser window and save the file in "
             "Downloads, e.g. the PDF or file ChatGPT just made ('download it'). link: words of the link, "
             "if there are several.",
             params([], link={"type": "string"}), download_from_page, timeout=90),
    ]
