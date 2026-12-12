"""Downloads: names, refusing web pages, background downloads, and download links on a page (no real internet)."""

import asyncio

import httpx
import pytest

from app.tools import downloads, files


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def web(monkeypatch, tmp_path):
    """A fake internet: path -> (status, headers, body). Downloads go to tmp_path/Downloads."""
    pages: dict = {}
    toasts = []

    def handler(request):
        status, headers, body = pages.get(request.url.path, (404, {}, b""))
        if callable(body):  # a slow file: an async stream
            body = body()
        return httpx.Response(status, headers=headers, content=body)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(downloads, "downloads_folder", lambda: tmp_path / "Downloads")

    async def toast(title, body):
        toasts.append((title, body))

    monkeypatch.setattr(downloads, "_toast", toast)
    monkeypatch.setattr(downloads, "_jobs", {})
    monkeypatch.setattr(files, "_recent", {"found": [], "last": None})
    pages["toasts"] = toasts
    return pages


def test_file_name():
    assert downloads.file_name("https://x.com/files/Leave%20Letter.pdf") == "Leave Letter.pdf"
    assert downloads.file_name("https://x.com/get?id=3", 'attachment; filename="report.docx"') == "report.docx"
    assert downloads.file_name("https://x.com/d", "attachment; filename*=UTF-8''%E0%B0%B2.pdf") == "ల.pdf"
    assert downloads.file_name("https://x.com/a/b.zip", wanted="my backup") == "my backup.zip"  # keeps .zip
    assert downloads.file_name("https://x.com/", content_type="application/pdf") == "download.pdf"
    assert downloads.file_name('https://x.com/a:b"c.txt') == "a_b_c.txt"


def test_download_a_small_file(web, tmp_path):
    web["/letter"] = (200, {"content-type": "application/pdf",
                            "content-disposition": 'attachment; filename="leave.pdf"'}, b"%PDF-1.4 hi")
    out = run(downloads.download_file("https://example.com/letter"))
    assert out == {"name": "leave.pdf", "status": "done", "folder": "Downloads"}
    assert (tmp_path / "Downloads/leave.pdf").read_bytes() == b"%PDF-1.4 hi"
    assert files._recent["last"] == tmp_path / "Downloads/leave.pdf"  # "open it" next
    assert web["toasts"] == [("Download finished", "leave.pdf")]
    again = run(downloads.download_file("https://example.com/letter"))
    assert again["name"] == "leave (2).pdf"  # never overwrites
    assert not list((tmp_path / "Downloads").glob("*.part"))


@pytest.mark.skipif(not downloads.is_windows(), reason="Zone.Identifier streams are an NTFS thing")
def test_downloads_carry_the_mark_of_the_web(web, tmp_path):
    """SmartScreen / Office Protected View only work if the file says it came from the internet."""
    web["/tool.zip"] = (200, {"content-type": "application/zip"}, b"PK..")
    run(downloads.download_file("https://example.com/tool.zip#frag"))
    with open(f"{tmp_path / 'Downloads/tool.zip'}:Zone.Identifier", encoding="utf-8") as stream:
        mark = stream.read()
    assert "ZoneId=3" in mark and "HostUrl=https://example.com/tool.zip" in mark and "#frag" not in mark


def test_marking_never_breaks_a_download(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "is_windows", lambda: True)
    assert downloads.mark_from_internet(tmp_path / "no-such-folder" / "x.pdf", "https://e.com") is False
    monkeypatch.setattr(downloads, "is_windows", lambda: False)
    assert downloads.mark_from_internet(tmp_path / "x.pdf") is False


def test_web_pages_and_errors_are_refused(web, tmp_path):
    web["/watch"] = (200, {"content-type": "text/html; charset=utf-8"}, b"<html></html>")
    assert "web page, not a file" in run(downloads.download_file("https://youtube.com/watch"))["error"]
    assert "error 404" in run(downloads.download_file("https://example.com/missing.zip"))["error"]
    assert "isn't a download link" in run(downloads.download_file("not a link"))["error"]
    assert not (tmp_path / "Downloads").exists() or not list((tmp_path / "Downloads").iterdir())


def test_an_app_installer_is_saved_but_never_run(web):
    web["/app.apk"] = (200, {"content-type": "application/vnd.android.package-archive"}, b"PK")
    out = run(downloads.download_file("https://example.com/app.apk"))
    assert out["status"] == "done" and "won't run it" in out["note"]


def test_a_big_download_carries_on_in_the_background(web, tmp_path, monkeypatch):
    async def slowly():
        for part in (b"mov", b"ie!"):
            await asyncio.sleep(0.05)
            yield part

    web["/movie.mp4"] = (200, {"content-type": "video/mp4", "content-length": "6"}, slowly)
    monkeypatch.setattr(downloads, "WAIT_BEFORE_REPLY", 0.01)

    async def scenario():
        first = await downloads.download_file("https://example.com/movie.mp4")
        status_while = await downloads.download_status()
        await asyncio.gather(*downloads._tasks)
        return first, status_while, await downloads.download_status()

    first, during, after = run(scenario())
    assert first["status"] == "downloading" and "notification" in first["note"]
    assert during["downloads"][0]["status"] == "downloading"
    assert after["downloads"] == [{"name": "movie.mp4", "status": "done"}]
    assert (tmp_path / "Downloads/movie.mp4").read_bytes() == b"movie!"


def test_download_status_with_nothing():
    downloads._jobs.clear()
    assert run(downloads.download_status())["downloads"] == []


def test_download_from_page_without_a_link(monkeypatch):
    class Page:
        async def evaluate(self, script, arg=None):
            assert script == downloads.LINK_JS
            return None

    async def page():
        return Page()

    monkeypatch.setattr(downloads.files, "_recent", {"found": [], "last": None})
    from app.tools import forms

    monkeypatch.setattr(forms.BROWSER, "page", page)
    out = run(downloads.download_from_page("letter"))
    assert "don't see a download link" in out["error"] and "letter" in out["error"]


def test_a_download_stops_before_the_disk_fills_up(web, tmp_path, monkeypatch):
    """No size from the server, so only the free space can stop it; the half file is removed."""
    import shutil
    from collections import namedtuple

    web["/big.bin"] = (200, {"content-type": "application/octet-stream"}, b"x" * (downloads.CHUNK * 3))
    monkeypatch.setattr(downloads, "CHECK_SPACE_EVERY", 1)
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(10**12, 10**12, 10 * 1024 * 1024))
    out = run(downloads.download_file("https://example.com/big.bin"))
    assert out["status"] == "failed" and "almost full" in out["error"]
    assert not list((tmp_path / "Downloads").iterdir())
    assert web["toasts"][-1] == ("Download failed", "big.bin")


@pytest.mark.parametrize("name,pretends", [("invoice.pdf.exe", "a PDF"), ("Photo.JPG.scr", "a photo"),
                                           ("salary.xlsx.js", "an Excel file"), ("song.mp3.lnk", "a song"),
                                           ("report.pdf", None), ("setup.exe", None), ("v1.2.exe", None),
                                           ("archive.tar.gz", None)])
def test_disguised_programs_are_spotted(name, pretends):
    assert downloads.disguised(name) == pretends


def test_a_disguised_download_gets_a_warning(web):
    web["/bill"] = (200, {"content-type": "application/octet-stream",
                          "content-disposition": 'attachment; filename="bill.pdf.exe"'}, b"MZ")
    out = run(downloads.download_file("https://example.com/bill"))
    assert "looks like a PDF but is a program" in out["warning"] and "note" not in out
