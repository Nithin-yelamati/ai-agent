"""Laptop tools + Laptop agent (Jai Surya). OS calls are mocked, so this runs on any CI machine."""

import asyncio
import os
import subprocess
import time

import pytest

from app.agents.base import AgentRegistry, Task
from app.agents.laptop import LaptopAgent, laptop_tools
from app.agents.tool_contract import check_tools
from app.tools import _shell, apps, files, keyboard, screen, system
from tests.test_agents import ScriptedLLM, call, say, tool_results


def run(coro):
    return asyncio.run(coro)


def done(stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


class Recorder:
    """Stands in for _shell.run / _shell.powershell: records calls, returns scripted output."""

    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.outputs.pop(0) if self.outputs else done()


@pytest.fixture
def windows(monkeypatch):
    for module in (apps, system, keyboard):
        monkeypatch.setattr(module, "is_windows", lambda: True)
    monkeypatch.setattr(_shell, "foreground_title", lambda: "")  # not the real window running the tests
    monkeypatch.setattr(_shell, "foreground_exe", lambda: "Code.exe")


# ---- apps ---------------------------------------------------------------------


def test_find_app_tries_known_launch_targets_in_order(monkeypatch):
    monkeypatch.setattr(apps, "_app_paths", lambda exe: None)
    monkeypatch.setattr(apps, "_start_menu",
                        lambda n: r"C:\SM\Visual Studio Code.lnk" if n == "Visual Studio Code" else None)
    monkeypatch.setattr(apps.shutil, "which", lambda n: None)
    assert apps.find_app("  the VS  Code app ") == r"C:\SM\Visual Studio Code.lnk"
    assert apps.find_app("Settings") == "ms-settings:"


def test_normalize_drops_browser_after_a_known_browser():
    assert apps.normalize("Brave browser") == "brave"
    assert apps.normalize("the Chrome web browser") == "chrome"
    assert apps.normalize("Tor Browser") == "tor browser"  # not a known app without "browser"
    assert apps.normalize("browser") == "browser"


def test_find_app_unknown_name_uses_start_menu_then_path(monkeypatch):
    monkeypatch.setattr(apps, "_app_paths", lambda exe: None)
    monkeypatch.setattr(apps, "_start_menu", lambda n: None)
    monkeypatch.setattr(apps.shutil, "which", lambda n: r"C:\Tools\zoom.exe" if n == "zoom.exe" else None)
    assert apps.find_app("Zoom") == r"C:\Tools\zoom.exe"
    assert apps.find_app("Nothing Here") is None


@pytest.mark.parametrize("name", [r"C:\Users\me\Downloads\setup.exe", "../evil.exe", r"\\server\share\x.exe",
                                  "ms-msdt:", "search-ms:query=x", "file:///C:/x.exe", ".\\tool.exe"])
def test_open_app_never_runs_paths_or_links(monkeypatch, name):
    """open_app is for app names; a path would run a downloaded program, a link a Windows handler."""
    monkeypatch.setattr(apps, "_app_paths", lambda exe: exe)
    monkeypatch.setattr(apps, "_start_menu", lambda n: n)
    monkeypatch.setattr(apps.shutil, "which", lambda n: n)
    assert apps.find_app(name) is None
    assert apps.find_app("Settings") == "ms-settings:"  # known apps keep their own links


def test_open_app(monkeypatch, windows):
    launched = []
    monkeypatch.setattr(apps, "find_app", lambda n: r"C:\chrome.exe" if n == "Chrome" else None)
    monkeypatch.setattr(apps, "_launch", launched.append)
    assert run(apps.open_app("Chrome")) == {"opened": "Chrome"}
    assert launched == [r"C:\chrome.exe"]
    assert "couldn't find" in run(apps.open_app("Foo"))["error"]


def test_open_app_site_in_a_browser_opens_the_website(monkeypatch, windows):
    from app.tools import browser

    monkeypatch.setattr(apps, "find_app", lambda n: None)
    opened = []

    async def open_website(site, browser=None):
        opened.append((site, browser))
        return {"opened": site, "browser": browser}

    monkeypatch.setattr(browser, "open_website", open_website)
    assert run(apps.open_app("YouTube in Chrome")) == {"opened": "YouTube", "browser": "Chrome"}
    assert run(apps.open_app("Gmail on the Brave browser"))["browser"] == "Brave"
    assert opened == [("YouTube", "Chrome"), ("Gmail", "Brave")]
    assert "couldn't find" in run(apps.open_app("Notes in Safari"))["error"]  # not a browser we know


def test_tools_say_so_when_not_on_windows(monkeypatch):
    monkeypatch.setattr(apps, "is_windows", lambda: False)
    monkeypatch.setattr(system, "is_windows", lambda: False)
    assert run(apps.open_app("Chrome")) == _shell.NOT_WINDOWS
    assert run(system.set_volume(50)) == _shell.NOT_WINDOWS


def test_close_app_is_graceful_and_protects_windows(monkeypatch, windows):
    shell = Recorder(done('"chrome.exe","123"'), done("SUCCESS"))
    monkeypatch.setattr(apps, "run", shell)
    assert run(apps.close_app("Google Chrome")) == {"closed": "Google Chrome"}
    assert shell.calls[1][0][0] == ["taskkill", "/IM", "chrome.exe"]  # no /F: app may ask to save

    assert "won't close" in run(apps.close_app("File Explorer"))["error"]
    monkeypatch.setattr(apps, "run", Recorder(done("INFO: No tasks are running")))
    assert "isn't running" in run(apps.close_app("Notepad"))["error"]


def test_close_app_finds_an_unknown_app_by_its_description(monkeypatch, windows):
    shell = Recorder(done("INFO: No tasks are running"), done("SUCCESS"))
    ps = Recorder(done("ms-teams\n"))
    monkeypatch.setattr(apps, "run", shell)
    monkeypatch.setattr(apps, "powershell", ps)
    assert run(apps.close_app("Microsoft Teams")) == {"closed": "Microsoft Teams"}
    assert shell.calls[1][0][0] == ["taskkill", "/IM", "ms-teams.exe"]
    assert ps.calls[0][1] == {"query": "microsoft teams"}  # the name goes in as data, not code
    monkeypatch.setattr(apps, "run", Recorder(done("INFO: No tasks are running")))
    monkeypatch.setattr(apps, "powershell", Recorder(done("")))
    assert "isn't running" in run(apps.close_app("Zoom Workplace"))["error"]
    monkeypatch.setattr(apps, "powershell", Recorder(done("explorer\n")))
    assert "won't close" in run(apps.close_app("Windows Explorer"))["error"]


def test_close_it_means_the_app_just_opened(monkeypatch, windows):
    monkeypatch.setattr(apps, "find_app", lambda n: r"C:\Windows\notepad.exe")
    monkeypatch.setattr(apps, "_launch", lambda target: None)
    assert run(apps.close_app("it")) == apps.WHICH_APP  # nothing opened yet: ask, don't guess
    run(apps.open_app("Notepad"))
    shell = Recorder(done('"notepad.exe","9"'), done("SUCCESS"))
    monkeypatch.setattr(apps, "run", shell)
    assert run(apps.close_app("it")) == {"closed": "Notepad"}
    assert shell.calls[1][0][0] == ["taskkill", "/IM", "notepad.exe"]
    assert run(apps.close_app("that one")) == apps.WHICH_APP  # it's closed: no longer "it"


def test_switch_to_it_goes_back_to_the_app_just_opened(monkeypatch, windows):
    monkeypatch.setattr(apps, "find_app", lambda n: r"C:\spotify.exe")
    monkeypatch.setattr(apps, "_launch", lambda target: None)
    run(apps.open_app("Spotify"))
    ps = Recorder(done("Spotify Premium\n"))
    monkeypatch.setattr(apps, "powershell", ps)
    assert run(apps.switch_to_app("that")) == {"switched_to": "Spotify Premium"}
    assert ps.calls[0][1] == {"query": "spotify", "process": "spotify"}


def test_switch_to_app_passes_the_name_as_data_not_code(monkeypatch, windows):
    ps = Recorder(done("Inbox - Google Chrome\n"), done(""))
    monkeypatch.setattr(apps, "powershell", ps)
    assert run(apps.switch_to_app("Chrome")) == {"switched_to": "Inbox - Google Chrome"}
    script, kwargs = ps.calls[0][0][0], ps.calls[0][1]
    assert kwargs == {"query": "chrome", "process": "chrome"} and "chrome" not in script.lower()
    assert "no open window" in run(apps.switch_to_app("x'; Remove-Item C:\\")).get("error", "")


def test_list_open_apps(monkeypatch, windows):
    monkeypatch.setattr(apps, "powershell", Recorder(done('{"ProcessName":"Code","MainWindowTitle":"x.py"}')))
    assert run(apps.list_open_apps()) == {"apps": [{"app": "Code", "window": "x.py"}]}


# ---- system -------------------------------------------------------------------


@pytest.fixture
def presses(monkeypatch, windows):
    pressed = []
    monkeypatch.setattr(system, "_press", lambda vk, times: pressed.append((vk, times)))
    return pressed


def test_set_volume_goes_to_zero_then_up(presses):
    assert run(system.set_volume(37)) == {"volume": 36}
    assert presses == [(system.VK_VOLUME_DOWN, 50), (system.VK_VOLUME_UP, 18)]
    presses.clear()
    assert run(system.set_volume(150)) == {"volume": 100}
    assert presses[-1] == (system.VK_VOLUME_UP, 50)


def test_change_volume(presses):
    assert run(system.change_volume(-20)) == {"changed_by": -20}
    assert presses == [(system.VK_VOLUME_DOWN, 10)]


def test_lock_says_so_when_windows_refuses(monkeypatch, windows):
    monkeypatch.setattr(system, "_lock", lambda: True)
    assert run(system.lock_screen()) == {"locked": True}
    monkeypatch.setattr(system, "_lock", lambda: False)  # locking turned off by a policy
    assert "Windows+L" in run(system.lock_screen())["error"]


def test_shutdown_waits_and_can_be_cancelled(monkeypatch, windows):
    shell = Recorder(done(), done())
    monkeypatch.setattr(system, "run", shell)
    assert run(system.shutdown_computer())["in_seconds"] == system.SHUTDOWN_DELAY
    assert run(system.cancel_shutdown()) == {"cancelled": True}
    assert [c[0][0] for c in shell.calls] == [["shutdown", "/s", "/t", "15"], ["shutdown", "/a"]]


def test_brightness_on_a_screen_without_support(monkeypatch, windows):
    monkeypatch.setattr(system, "powershell", Recorder(done("unsupported")))
    assert "can't be changed" in run(system.set_brightness(50))["error"]
    ps = Recorder(done("ok"))
    monkeypatch.setattr(system, "powershell", ps)
    assert run(system.set_brightness(70)) == {"brightness": 70}
    assert ps.calls[0][1] == {"level": "70"}


def test_change_brightness_in_one_step(monkeypatch, windows):
    ps = Recorder(done(" 80 "))
    monkeypatch.setattr(system, "powershell", ps)
    assert run(system.change_brightness(20)) == {"brightness": 80}
    assert len(ps.calls) == 1 and ps.calls[0][1] == {"by": "20"}  # PowerShell started once, not twice
    monkeypatch.setattr(system, "powershell", Recorder(done("unsupported")))
    assert "can't be changed" in run(system.change_brightness(-20))["error"]


# ---- files --------------------------------------------------------------------


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setattr(_shell, "home", lambda: tmp_path)
    monkeypatch.setattr(files, "home", lambda: tmp_path)
    monkeypatch.setattr(files, "_recent", {"found": [], "last": None})
    monkeypatch.setattr(files, "_clipboard", {"path": None, "cut": False})

    def make(rel: str, age_days: float = 0) -> str:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))
        return str(path)

    return make


def test_latest_download_then_open_the_first_one(profile, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(files, "_open", opened.append)
    profile("Downloads/notes.txt", age_days=3)
    new = profile("Downloads/ticket.pdf", age_days=0.1)
    profile("Downloads/movie.mp4.crdownload")  # still downloading: not a file to open
    (tmp_path / "Downloads" / "photos").mkdir()  # folders aren't "downloads"
    out = run(files.recent_files())
    assert [(f["number"], f["name"]) for f in out["files"]] == [(1, "ticket.pdf"), (2, "notes.txt")]
    assert run(files.open_file("the first one")) == {"opened": "ticket.pdf"}
    assert [str(p) for p in opened] == [new]
    assert run(files.recent_files("downloads", count=1))["files"][0]["path"] == new
    assert "couldn't find a folder" in run(files.recent_files("Nowhere"))["error"]


def test_find_file_ignores_filler_words(profile):
    resume = profile("Documents/Resume_2025.pdf")
    out = run(files.find_file("my resume file"))
    assert [f["path"] for f in out["files"]] == [resume]
    assert files._query_words("the file") == ["the", "file"]  # nothing else: keep them


def test_find_file_matches_all_words_newest_first(profile):
    new = profile("Documents/Resume_2025.pdf", age_days=1)
    old = profile("Downloads/resume-old.pdf", age_days=30)
    profile("Downloads/resume.docx")
    profile("Documents/node_modules/resume.pdf")
    profile("Documents/.cache/resume.pdf")

    out = run(files.find_file("resume pdf"))
    assert [f["path"] for f in out["files"]] == [new, old]
    assert out["files"][0]["folder"] == "Documents"

    in_downloads = run(files.find_file("resume", folder="my downloads"))
    assert {f["name"] for f in in_downloads["files"]} == {"resume-old.pdf", "resume.docx"}
    assert "couldn't find a folder" in run(files.find_file("x", folder="nowhere"))["error"]


def test_find_file_stops_at_the_time_budget(profile, monkeypatch):
    profile("Documents/a/notes.txt")
    monkeypatch.setattr(files, "SEARCH_SECONDS", -1)
    assert "stopped early" in run(files.find_file("notes"))["note"]


def test_open_file_refuses_programs(profile, monkeypatch):
    opened = []
    monkeypatch.setattr(files, "_open", opened.append)
    doc = profile("Documents/plan.pdf")
    assert run(files.open_file(doc)) == {"opened": "plan.pdf"}
    assert "program or script" in run(files.open_file(profile("Downloads/setup.exe")))["error"]
    assert "no file" in run(files.open_file(doc + ".missing"))["error"]
    for runs_something in ("Desktop/Game.lnk", "Downloads/tool.jar", "Desktop/site.url", "Downloads/help.CHM",
                           "Downloads/invoice.iso", "Downloads/fix.py", "Downloads/disk.vhdx",
                           "Downloads/a.appinstaller",
                           "Downloads/report.pdf.scf", "Downloads/x.settingcontent-ms"):
        assert "program or script" in run(files.open_file(profile(runs_something)))["error"]
    assert len(opened) == 1


def test_open_the_second_one_after_a_search(profile, monkeypatch):
    opened = []
    monkeypatch.setattr(files, "_open", opened.append)
    new = profile("Documents/Resume_2025.pdf", age_days=1)
    old = profile("Downloads/resume-old.pdf", age_days=30)
    out = run(files.find_file("resume"))
    assert [f["number"] for f in out["files"]] == [1, 2]
    assert run(files.open_file("the second one")) == {"opened": "resume-old.pdf"}
    assert run(files.open_file("it")) == {"opened": "resume-old.pdf"}  # the one just opened
    assert run(files.open_file("1st")) == {"opened": "Resume_2025.pdf"}
    assert [str(p) for p in opened] == [old, old, new]
    assert "Which one" in run(files.open_file("the fifth one"))["error"]  # only two were found
    assert run(files.open_file("documents")) == {"opened": "Documents"}  # a folder name stays a folder


def test_open_file_says_why_it_could_not(profile, monkeypatch):
    path = profile("Downloads/scan.heic")

    def no_app(p):
        exc = OSError(22, "No application is associated with the specified file for this operation")
        exc.winerror = files.NO_APP_FOR_FILE
        raise exc

    monkeypatch.setattr(files, "_open", no_app)
    assert run(files.open_file(path)) == {
        "error": "I couldn't open scan.heic: no app on this laptop opens .heic files."}
    assert files._recent["last"] is None  # it didn't open, so it isn't "it"

    def locked(p):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(files, "_open", locked)
    assert run(files.open_file(path)) == {"error": "I couldn't open scan.heic: Access is denied"}


def test_open_it_needs_one_clear_file(profile, monkeypatch):
    monkeypatch.setattr(files, "_open", lambda p: None)
    profile("Documents/a.pdf")
    profile("Documents/b.pdf")
    run(files.find_file("pdf"))
    out = run(files.open_file("that one"))  # two found, none opened yet: ask
    assert "Which one" in out["error"] and sorted(f[3:] for f in out["found"]) == ["a.pdf", "b.pdf"]


def test_move_file_never_overwrites(profile, tmp_path):
    src = profile("Downloads/photo.jpg")
    (tmp_path / "Pictures").mkdir()
    assert run(files.move_file(src, "pictures"))["moved"] == "photo.jpg"
    assert (tmp_path / "Pictures/photo.jpg").exists() and not os.path.exists(src)

    again = profile("Downloads/photo.jpg")
    assert "didn't overwrite" in run(files.move_file(again, "Pictures"))["error"]
    assert "no folder" in run(files.move_file(again, "Nowhere"))["error"]


def test_move_file_says_when_the_file_is_in_use(profile, tmp_path, monkeypatch):
    src = profile("Downloads/report.docx")
    (tmp_path / "Documents").mkdir()

    def in_use(a, b):
        raise PermissionError(32, "The process cannot access the file because it is being used")

    monkeypatch.setattr(files.shutil, "move", in_use)
    assert "it's open in an app" in run(files.move_file(src, "documents"))["error"]
    assert os.path.exists(src)


def test_list_folder_folders_first_then_newest(profile, tmp_path):
    profile("Documents/old.txt", age_days=3)
    profile("Documents/new.txt")
    (tmp_path / "Documents/Projects").mkdir()
    out = run(files.list_folder("documents"))
    assert [i["name"] for i in out["items"]] == ["Projects", "new.txt", "old.txt"] and out["total"] == 3
    assert "couldn't find" in run(files.list_folder("nowhere"))["error"]
    assert files._recent["found"][1].name == "new.txt"  # "open the second one" next


def test_copy_file_never_overwrites(profile, tmp_path):
    src = profile("Downloads/photo.jpg")
    (tmp_path / "Pictures").mkdir()
    assert run(files.copy_file(src, "pictures"))["saved_as"] == "photo.jpg"
    assert run(files.copy_file(src, "pictures"))["saved_as"] == "photo (2).jpg"
    assert os.path.exists(src) and (tmp_path / "Pictures/photo (2).jpg").exists()
    assert "no folder" in run(files.copy_file(src, "Nowhere"))["error"]
    assert "no file" in run(files.copy_file(str(tmp_path / "gone.txt"), "pictures"))["error"]


def test_copy_a_whole_folder(profile, tmp_path):
    profile("Documents/Trip/a.jpg")
    (tmp_path / "Desktop").mkdir()
    run(files.copy_file(str(tmp_path / "Documents/Trip"), "desktop"))
    assert (tmp_path / "Desktop/Trip/a.jpg").exists()


def test_rename_keeps_the_extension_and_never_overwrites(profile, tmp_path):
    src = profile("Documents/budget.xlsx")
    profile("Documents/taken.xlsx")
    assert run(files.rename_file(src, "budget 2025")) == {"renamed": "budget.xlsx", "to": "budget 2025.xlsx"}
    assert (tmp_path / "Documents/budget 2025.xlsx").exists()
    assert "already" in run(files.rename_file(str(tmp_path / "Documents/taken.xlsx"), "budget 2025"))["error"]
    assert "can't be a file name" in run(files.rename_file(str(tmp_path / "Documents/taken.xlsx"), "a/b"))["error"]
    assert run(files.rename_file("it", "final"))["to"] == "final.xlsx"  # "it" = the file just renamed


def test_new_folder(profile, tmp_path):
    (tmp_path / "Desktop").mkdir()
    assert run(files.new_folder("Trip photos")) == {"made_folder": "Trip photos", "in": str(tmp_path / "Desktop")}
    assert (tmp_path / "Desktop/Trip photos").is_dir()
    assert "already" in run(files.new_folder("Trip photos"))["error"]
    assert "can't be" in run(files.new_folder("a:b"))["error"]


def test_delete_goes_to_the_recycle_bin(profile, tmp_path, monkeypatch):
    src = profile("Downloads/junk.zip")

    async def recycle(script, timeout=15, **args):
        assert "SendToRecycleBin" in script and args == {"path": src}  # the path is never in the script
        os.remove(args["path"])
        return done()

    monkeypatch.setattr(files, "powershell", recycle)
    assert run(files.delete_file(src))["deleted"] == "junk.zip"
    assert "no file" in run(files.delete_file(src))["error"]
    (tmp_path / "Documents").mkdir()
    assert "won't delete" in run(files.delete_file(str(tmp_path / "Documents")))["error"]


def test_delete_that_fails(profile, monkeypatch):
    src = profile("Downloads/open.docx")
    monkeypatch.setattr(files, "powershell", Recorder(done("", 1)))
    assert "couldn't delete" in run(files.delete_file(src))["error"] and os.path.exists(src)


def test_cut_then_paste_moves_and_copy_then_paste_copies(profile, tmp_path, monkeypatch):
    monkeypatch.setattr(files, "_clipboard", {"path": None, "cut": False})
    assert "Nothing to paste" in run(files.paste_file("documents"))["error"]
    src = profile("Downloads/report.pdf")
    (tmp_path / "Documents").mkdir()
    assert run(files.cut_or_copy_file(src, cut=True))["cut"] == "report.pdf"
    assert "already in" in run(files.paste_file("downloads"))["error"]
    assert run(files.paste_file("documents"))["moved"] == "report.pdf"
    assert not os.path.exists(src) and (tmp_path / "Documents/report.pdf").exists()
    assert "Nothing to paste" in run(files.paste_file("desktop"))["error"]  # a cut is pasted once

    run(files.cut_or_copy_file(str(tmp_path / "Documents/report.pdf")))
    (tmp_path / "Desktop").mkdir()
    assert run(files.paste_file("desktop"))["copied"] == "report.pdf"
    assert run(files.paste_file("desktop"))["saved_as"] == "report (2).pdf"  # a copy can be pasted again


def test_risky_file_tools_ask_first():
    tools = {t.name: t for t in laptop_tools()}
    assert tools["delete_file"].confirm and tools["rename_file"].confirm
    assert not tools["copy_file"].confirm and not tools["list_folder"].confirm


# ---- screen + keyboard ------------------------------------------------------------


def test_screenshot_saved_in_pictures(profile, tmp_path, monkeypatch):
    (tmp_path / "Pictures").mkdir()
    saved = []
    monkeypatch.setattr(screen, "_grab", saved.append)
    out = run(screen.take_screenshot())
    assert out["folder"] == str(tmp_path / "Pictures" / "Screenshots")
    assert saved[0].name.startswith("assistant-") and saved[0].suffix == ".png"


def test_screenshot_of_the_window_in_front(profile, tmp_path, monkeypatch):
    (tmp_path / "Pictures").mkdir()
    grabbed = []
    monkeypatch.setattr(screen, "is_windows", lambda: True)
    monkeypatch.setattr(screen, "_grab_window", grabbed.append)
    monkeypatch.setattr(screen, "_grab", lambda path: pytest.fail("not the whole screen"))
    out = run(screen.take_screenshot("window"))
    assert out["of"] == "window" and grabbed[0].suffix == ".png" and "copied" not in out


def test_screenshot_with_no_window_in_front(profile, monkeypatch):
    def nothing(path):
        raise LookupError(screen.NO_WINDOW)

    monkeypatch.setattr(screen, "is_windows", lambda: True)
    monkeypatch.setattr(screen, "_grab_window", nothing)
    assert run(screen.take_screenshot("this window")) == {"error": screen.NO_WINDOW}


def test_screenshot_of_an_area_opens_the_snipping_tool(monkeypatch):
    sent = []
    monkeypatch.setattr(screen, "is_windows", lambda: True)
    monkeypatch.setattr(keyboard, "_send", sent.append)
    monkeypatch.setattr(screen, "_grab", lambda path: pytest.fail("Windows takes this one"))
    out = run(screen.take_screenshot("snip"))
    assert out["snipping"] and sent == [keyboard.chord((screen.VK_LWIN, keyboard.VK_SHIFT, ord("S")))]


def test_screenshot_copied_to_paste(profile, tmp_path, monkeypatch):
    (tmp_path / "Pictures").mkdir()
    monkeypatch.setattr(screen, "_grab", lambda path: None)
    ps = Recorder(done(), done("", 1))
    monkeypatch.setattr(screen, "powershell", ps)
    out = run(screen.take_screenshot(copy=True))
    assert out["copied"] is True and ps.calls[0][1] == {"path": out["path"]}
    out = run(screen.take_screenshot(copy=True))
    assert out["copied"] is False and "didn't let me copy" in out["note"]


def test_screenshot_of_something_unknown():
    assert "not 'my bank'" in run(screen.take_screenshot("my bank"))["error"]


def test_screen_tools_say_so_when_the_screen_cant_be_captured(profile, monkeypatch):
    def locked(path, all_screens=True):
        raise OSError("screen grab failed")  # what Pillow says on the lock screen

    monkeypatch.setattr(screen, "_grab", locked)
    monkeypatch.setattr(screen, "is_windows", lambda: True)
    assert run(screen.take_screenshot()) == {"error": screen.NO_SCREEN}
    assert run(screen.read_screen()) == {"error": screen.NO_SCREEN}


# A YouTube page as OCR sees it: line, x, y, width, height, word
YOUTUBE_WORDS = "\n".join([
    "0\t100\t50\t80\t20\t", "0\t100\t50\t80\t20\tComments",
    "1\t100\t100\t40\t20\tAdd", "1\t145\t100\t10\t20\ta", "1\t160\t100\t90\t20\tcomment...",
    "2\t600\t140\t60\t20\tCancel", "2\t700\t140\t80\t20\tComment",
    "3\t100\t200\t60\t20\tGreat", "3\t165\t200\t60\t20\tsong!",
    "garbage line", "4\tx\t1\t1\t1\tbad",
])


def test_parse_words_skips_bad_rows():
    words = screen.parse_words(YOUTUBE_WORDS)
    assert [w["text"] for w in words][:3] == ["Comments", "Add", "a"]  # the empty word is skipped
    assert words[1] == {"line": 1, "x": 100, "y": 100, "w": 40, "h": 20, "text": "Add"}
    assert len(words) == 8


def test_find_text_on_one_line_any_case_and_punctuation():
    words = screen.parse_words(YOUTUBE_WORDS)
    [box] = screen.find_text(words, "add a COMMENT")
    assert (box["x"], box["y"]) == ((100 + 250) // 2, 110) and box["whole_line"]
    assert screen.find_text(words, "a comment great") == []  # not across lines
    assert screen.find_text(words, "") == []
    both = screen.find_text(words, "comment")  # in "Add a comment..." and the button
    assert len(both) == 2
    assert screen.best_match(both) == "several"
    assert screen.best_match(both, 2)["line"] == "Cancel Comment"
    assert "only see it 2" in screen.best_match(both, 3)
    tel = [{"line": 0, "x": 0, "y": 0, "w": 10, "h": 10, "text": "పేరు"}]
    assert screen.find_text(tel, "పేరు")


def test_best_match_prefers_a_line_of_its_own():
    found = [{"x": 1, "y": 1, "line": "Search the docs", "words_on_line": 3, "whole_line": False},
             {"x": 1, "y": 9, "line": "Search", "words_on_line": 1, "whole_line": True}]
    assert screen.best_match(found)["y"] == 9


async def _async(value):
    return value


@pytest.fixture
def ocr_screen(monkeypatch):
    clicks = []
    monkeypatch.setattr(screen, "is_windows", lambda: True)
    monkeypatch.setattr(screen, "_words", lambda: _async(screen.parse_words(YOUTUBE_WORDS)))
    monkeypatch.setattr(screen, "_click", lambda x, y: clicks.append((x, y)))
    monkeypatch.setattr(screen, "_window", lambda: "Song - YouTube")
    real_sleep = asyncio.sleep
    monkeypatch.setattr(screen.asyncio, "sleep", lambda s: real_sleep(0))
    return clicks


def test_click_on_screen(ocr_screen):
    out = run(screen.click_on_screen("Add a comment"))
    assert out == {"clicked": "Add a comment", "on_line": "Add a comment...", "window": "Song - YouTube"}
    assert ocr_screen == [(175, 110)]
    assert "can't see" in run(screen.click_on_screen("Subscribe"))["error"]
    assert run(screen.click_on_screen("great song"))["clicked"] == "great song"
    unclear = run(screen.click_on_screen("a"))  # only in "Add a comment..." once
    assert unclear["clicked"] == "a"


def test_click_on_screen_asks_which_when_unclear(monkeypatch, ocr_screen):
    twice = YOUTUBE_WORDS + "\n5\t100\t300\t60\t20\tGreat\n5\t165\t300\t60\t20\tsong!\n5\t230\t300\t60\t20\tyes"
    monkeypatch.setattr(screen, "_words", lambda: _async(screen.parse_words(twice)))
    out = run(screen.click_on_screen("great song"))  # one line is exactly it: that one
    assert out["on_line"] == "Great song!" and ocr_screen == [(162, 210)]
    twice += "\n6\t100\t400\t60\t20\tGreat\n6\t165\t400\t60\t20\tsong"
    monkeypatch.setattr(screen, "_words", lambda: _async(screen.parse_words(twice)))
    out = run(screen.click_on_screen("great song"))
    assert "3 times" in out["error"] and len(out["places"]) == 3
    assert run(screen.click_on_screen("great song", number=2))["on_line"] == "Great song! yes"


def test_click_on_screen_never_presses_send_buttons(ocr_screen):
    for button in ("Comment", "send", "Post", "Pay now", "place order"):
        assert "send_now" in run(screen.click_on_screen(button))["error"]
    assert ocr_screen == []


def test_send_now_clicks_the_button_not_the_comment_box(ocr_screen):
    assert run(screen.send_now("Comment"))["on_line"] == "Cancel Comment"
    assert ocr_screen == [(740, 150)]


def test_send_now_enter(monkeypatch, ocr_screen):
    sent = []
    monkeypatch.setattr(keyboard, "_send", sent.append)
    assert run(screen.send_now("Enter")) == {"pressed": "Enter", "window": "Song - YouTube"}
    assert sent == [keyboard.chord((keyboard.VK_RETURN,))] and ocr_screen == []


def test_send_now_asks_first():
    tools = {t.name: t for t in laptop_tools()}
    assert "{button}" in tools["send_now"].confirm
    assert not tools["click_on_screen"].confirm


def test_key_events_unicode_and_safe_new_lines():
    events = keyboard.key_events("a\nత😀")
    unicode = keyboard.KEYEVENTF_UNICODE
    up = keyboard.KEYEVENTF_KEYUP
    assert events[:2] == [(0, ord("a"), unicode), (0, ord("a"), unicode | up)]
    # new line = Shift+Enter, so a chat app never sends the message by itself
    assert events[2:6] == [(keyboard.VK_SHIFT, 0, 0), (keyboard.VK_RETURN, 0, 0),
                           (keyboard.VK_RETURN, 0, up), (keyboard.VK_SHIFT, 0, up)]
    assert events[6] == (0, ord("త"), unicode)
    assert [e[1] for e in events[8:]] == [0xD83D, 0xD83D, 0xDE00, 0xDE00]  # emoji = surrogate pair


def test_type_text(monkeypatch, windows):
    sent = []
    monkeypatch.setattr(keyboard, "_send", sent.append)
    assert run(keyboard.type_text("hi")) == {"typed_characters": 2}
    assert len(sent[0]) == 4
    monkeypatch.setattr(_shell, "foreground_title", lambda: "Untitled - Notepad")
    assert run(keyboard.type_text("hi")) == {"typed_characters": 2, "window": "Untitled - Notepad"}
    assert "too long" in run(keyboard.type_text("x" * 5000))["error"]


def test_type_text_never_runs_a_command_in_a_terminal(monkeypatch, windows):
    """In cmd / PowerShell / Windows Terminal, Shift+Enter is Enter: a typed new line would run it."""
    sent = []
    monkeypatch.setattr(keyboard, "_send", sent.append)
    for exe in ("WindowsTerminal.exe", "cmd.exe", "powershell.exe"):
        monkeypatch.setattr(_shell, "foreground_exe", lambda exe=exe: exe)
        assert "command line" in run(keyboard.type_text("del /s *\nexit"))["error"]
        assert run(keyboard.type_text("git status"))["typed_characters"] == 10  # one line, no Enter: fine
    monkeypatch.setattr(_shell, "foreground_exe", lambda: "WhatsApp.exe")
    assert run(keyboard.type_text("line one\nline two"))["typed_characters"] == 17
    assert len(sent) == 4


def test_paste_into_a_terminal_only_when_it_is_one_line(monkeypatch, windows):
    import subprocess

    sent, clip = [], {"text": "rm -rf build\nshutdown /s\n"}
    monkeypatch.setattr(keyboard, "_send", sent.append)

    async def no_wait(s):
        return None

    monkeypatch.setattr(keyboard.asyncio, "sleep", no_wait)

    async def ps(script, **kw):
        return subprocess.CompletedProcess([], 0, stdout=clip["text"], stderr="")

    monkeypatch.setattr(keyboard, "powershell", ps)
    monkeypatch.setattr(_shell, "foreground_exe", lambda: "WindowsTerminal.exe")
    assert "several lines" in run(keyboard.press_shortcut("paste"))["error"] and sent == []
    clip["text"] = "git status\r\n"
    assert run(keyboard.press_shortcut("paste"))["pressed"] == "paste"
    clip["text"] = "a\nb"
    monkeypatch.setattr(_shell, "foreground_exe", lambda: "WINWORD.EXE")
    assert run(keyboard.press_shortcut("paste"))["pressed"] == "paste" and len(sent) == 2


def test_press_shortcut(monkeypatch, windows):
    sent = []
    monkeypatch.setattr(keyboard, "_send", sent.append)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(keyboard.asyncio, "sleep", lambda s: real_sleep(0))
    assert run(keyboard.press_shortcut("Select all")) == {"pressed": "select_all"}
    assert sent == [keyboard.chord((keyboard.VK_CONTROL, ord("A")))]
    for unsafe in ("enter", "alt f4", "close tab"):
        assert "can_press" in run(keyboard.press_shortcut(unsafe))
    assert len(sent) == 1
    assert "enter" not in keyboard.SHORTCUTS
    assert run(keyboard.press_shortcut("next field")) == {"pressed": "next_field"}
    assert run(keyboard.press_shortcut("previous_field")) == {"pressed": "previous_field"}
    assert sent[-1] == keyboard.chord((keyboard.VK_SHIFT, keyboard.VK_TAB))


def test_read_clipboard(monkeypatch, windows):
    ps = Recorder(done("Hello\r\nworld\r\n"), done("\r\n"), done("", 1))
    monkeypatch.setattr(keyboard, "powershell", ps)
    assert run(keyboard.read_clipboard()) == {"text": "Hello\r\nworld", "truncated": False}
    assert run(keyboard.read_clipboard())["text"] == ""
    assert "error" in run(keyboard.read_clipboard())


def test_copy_to_clipboard_passes_text_safely(monkeypatch, windows):
    ps = Recorder(done(), done("", 1))
    monkeypatch.setattr(keyboard, "powershell", ps)
    text = "నమస్తే'; Remove-Item C:\\ -Recurse"
    assert run(keyboard.copy_to_clipboard(text))["copied_characters"] == len(text)
    script = ps.calls[0][0][0]
    assert text not in script and ps.calls[0][1] == {"text": text}  # an argument, never part of the script
    assert "error" in run(keyboard.copy_to_clipboard("hi"))
    assert "error" in run(keyboard.copy_to_clipboard(""))
    assert "too long" in run(keyboard.copy_to_clipboard("x" * 30000))["error"]
    assert len(ps.calls) == 2


# ---- the agent ------------------------------------------------------------------


def test_laptop_tools_follow_the_contract():
    tools = laptop_tools()
    assert check_tools(tools) == []
    risky = {t.name for t in tools if t.confirm}
    assert risky == {"close_tab", "fix_laptop", "close_app",
                     "sleep_computer", "shutdown_computer", "restart_computer", "move_file", "quit_jarvis",
                     "set_wifi", "submit_form", "send_now", "rename_file", "delete_file",
                     "press_on_page", "run_and_call_me",  # running a command asks first
                     "empty_recycle_bin",  # files gone for good: asks first
                     "delete_whatsapp_message",  # a sent message deleted: asks first
                     "update_jarvis"}  # a new version: asks first


def test_laptop_agent_opens_an_app(monkeypatch, windows):
    monkeypatch.setattr(apps, "find_app", lambda n: "code.lnk")
    monkeypatch.setattr(apps, "_launch", lambda target: None)
    llm = ScriptedLLM(call(("open_app", {"name": "VS Code"})), say("VS Code is open."))
    agent = LaptopAgent(llm, owner="Jai Surya")
    result = run(agent.run(Task("open VS Code")))
    assert result.ok and result.summary == "VS Code is open."
    assert tool_results(llm, 1) == {"open_app": {"opened": "VS Code"}}
    assert "Jai Surya" in llm.requests[0]["system"]


def test_laptop_agent_closes_only_after_yes(monkeypatch, windows):
    shell = Recorder(done('"chrome.exe"'), done("SUCCESS"))
    monkeypatch.setattr(apps, "run", shell)
    llm = ScriptedLLM(call(("close_app", {"name": "Chrome"})), say("Closed Chrome."))
    agent = LaptopAgent(llm)
    first = run(agent.run(Task("close chrome")))
    assert first.needs_confirmation and "Close Chrome?" in first.summary
    assert shell.calls == []  # nothing happened yet
    second = run(agent.confirm(first.needs_confirmation.id, approved=True))
    assert second.summary == "Closed Chrome." and second.data["close_app"] == {"closed": "Chrome"}


def test_laptop_agent_comments_on_a_video_after_yes(monkeypatch, windows, ocr_screen):
    sent = []
    monkeypatch.setattr(keyboard, "_send", sent.append)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(keyboard.asyncio, "sleep", lambda s: real_sleep(0))
    llm = ScriptedLLM(call(("click_on_screen", {"text": "Add a comment"})),
                      call(("type_text", {"text": "awesome song"})),
                      call(("send_now", {"button": "Comment"})),
                      say("Posted your comment."))
    agent = LaptopAgent(llm)
    first = run(agent.run(Task("comment awesome song on this video")))
    assert first.needs_confirmation and "Press Comment now" in first.summary
    assert ocr_screen == [(175, 110)] and len(sent) == 1  # clicked the box and typed, not posted yet
    second = run(agent.confirm(first.needs_confirmation.id, approved=True))
    assert second.summary == "Posted your comment." and ocr_screen[-1] == (740, 150)


def test_laptop_agent_asks_what_to_write_and_has_room_for_steps():
    agent = LaptopAgent(ScriptedLLM([]))
    assert "What should I" in agent.instructions and "never make the words up" in agent.instructions
    for tool in ("click_on_screen", "send_now", "read_clipboard", "copy_to_clipboard", "ask_ai_website"):
        assert tool in agent.instructions and tool in agent.tools
    assert agent.max_steps >= 8 and "ChatGPT" in agent.description


def test_laptop_agent_knows_files_downloads_and_pdfs():
    agent = LaptopAgent(ScriptedLLM([]))
    for tool in ("list_folder", "copy_file", "rename_file", "new_folder", "delete_file", "cut_or_copy_file",
                 "paste_file", "download_file", "download_from_page", "download_status", "copy_ai_answer",
                 "save_document"):
        assert tool in agent.instructions and tool in agent.tools, tool
    assert "downloads files and saves text as PDFs" in agent.description


def test_coordinator_can_delegate_to_laptop():
    registry = AgentRegistry()
    registry.register(LaptopAgent(ScriptedLLM()))
    names = [t.name for t in registry.delegation_tools()]
    assert "ask_laptop_agent" in names


def test_laptop_agent_knows_about_browser_control():
    agent = LaptopAgent(ScriptedLLM([]))
    assert "browser_control" in agent.instructions and "pauses or skips" in agent.description
    assert "browser_control" in {t.name for t in laptop_tools()}


def test_laptop_agent_knows_about_shortcuts():
    agent = LaptopAgent(ScriptedLLM([]))
    assert "press_shortcut" in agent.instructions and "copy/paste/undo/save" in agent.description


# ---- small JSON stores --------------------------------------------------------


def test_json_store_keeps_a_damaged_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))
    store = _shell.JsonStore("notes.json", {"notes": []})
    assert store.load() == {"notes": []}  # no file yet: the default
    store.path.write_text('{"notes": [{"text": "wifi password', encoding="utf-8")  # cut off
    assert store.load() == {"notes": []}
    broken = list(tmp_path.glob("notes.json.broken-*"))
    assert len(broken) == 1 and "wifi password" in broken[0].read_text(encoding="utf-8")
    store.save({"notes": [{"text": "new"}]})
    assert store.load() == {"notes": [{"text": "new"}]} and broken[0].exists()


ALREADY_OPEN = apps._already_open  # the real one (tests/conftest.py replaces it during every other test)


def test_open_an_app_that_is_already_open_brings_it_to_front(monkeypatch, windows):
    launched, switched = [], []

    async def running(image):
        return image in {"Code.exe", "explorer.exe"}

    async def switch_to_app(name):
        switched.append(name)
        return {"switched_to": "main.py - ai-agent - Visual Studio Code"}

    monkeypatch.setattr(apps, "_already_open", ALREADY_OPEN)
    monkeypatch.setattr(apps, "_running", running)
    monkeypatch.setattr(apps, "switch_to_app", switch_to_app)
    monkeypatch.setattr(apps, "find_app", lambda name: f"{name}.lnk")
    monkeypatch.setattr(apps, "_launch", launched.append)
    out = run(apps.open_app("VS Code"))
    assert out == {"opened": "VS Code", "already_open": True, "window": "main.py - ai-agent - Visual Studio Code"}
    assert launched == [] and switched == ["VS Code"]
    run(apps.open_app("VS Code", new_window=True))  # "open a new VS Code window"
    run(apps.open_app("File Explorer"))  # always a new window, even though explorer.exe runs
    run(apps.open_app("Spotify"))  # not running: started as usual
    assert launched == ["VS Code.lnk", "File Explorer.lnk", "Spotify.lnk"] and switched == ["VS Code"]


@pytest.mark.parametrize("raw,expect", [
    ((1, 8, 64, -1), {"battery": True, "percent": 64, "plugged_in": True, "charging": True}),
    ((0, 1, 80, 9000), {"battery": True, "percent": 80, "plugged_in": False, "charging": False,
                        "time_left": "2 h 30 min"}),
    ((0, 2, 12, 1500), {"battery": True, "percent": 12, "plugged_in": False, "charging": False,
                        "time_left": "25 min", "note": "The battery is low: plug in the charger soon."}),
    ((1, 128, 255, -1), {"battery": False, "note": "This computer has no battery; it runs on mains power."}),
])
def test_battery_status(raw, expect):
    assert system.describe_power(*raw) == expect


def test_battery_status_tool(monkeypatch, windows):
    monkeypatch.setattr(system, "_power_status", lambda: (0, 1, 55, 3600))
    assert run(system.battery_status())["time_left"] == "1 h 0 min"


def test_disk_space(monkeypatch, windows):
    from collections import namedtuple

    gb = 1024 ** 3
    usage = namedtuple("usage", "total used free")
    sizes = {"C:\\": usage(500 * gb, 470 * gb, 30 * gb), "D:\\": usage(1000 * gb, 100 * gb, 900 * gb)}
    monkeypatch.setattr(system, "_fixed_drives", lambda: ["C:\\", "D:\\", "E:\\"])
    import shutil

    def disk_usage(root):
        if root not in sizes:
            raise OSError("not ready")
        return sizes[root]

    monkeypatch.setattr(shutil, "disk_usage", disk_usage)
    out = run(system.disk_space())["drives"]
    assert out[0] == {"drive": "C:", "free_gb": 30.0, "total_gb": 500.0, "free_percent": 6,
                      "note": "Less than 10% free: Windows slows down and updates can fail. Clearing Downloads helps."}
    assert out[1] == {"drive": "D:", "free_gb": 900.0, "total_gb": 1000.0, "free_percent": 90}
    assert len(out) == 2  # E: wasn't ready: skipped


def test_system_usage(monkeypatch, windows):
    import subprocess

    raw = ('{"cpu": 92, "free_kb": 1000000, "total_kb": 8000000, "top": [{"name": "brave", "mb": 3596}, '
           '{"name": "Memory Compression", "mb": 1672}, {"name": "obs64", "mb": 400}]}')

    async def ps(script, **kw):
        return subprocess.CompletedProcess([], 0, stdout=raw, stderr="")

    monkeypatch.setattr(system, "powershell", ps)
    out = run(system.system_usage())
    assert out["cpu_percent"] == 92 and out["memory_used_percent"] == 88
    assert out["biggest_apps"][:2] == [{"app": "Brave", "memory_mb": 3596},
                                       {"app": "Windows memory compression", "memory_mb": 1672}]
    assert out["biggest_apps"][2] == {"app": "obs64", "memory_mb": 400}
    assert "processor is almost fully busy" in out["note"] and "memory is nearly full" in out["note"]

    async def broken(script, **kw):
        return subprocess.CompletedProcess([], 1, stdout="", stderr="no")

    monkeypatch.setattr(system, "powershell", broken)
    assert "error" in run(system.system_usage())


def test_undo_the_last_move_or_rename(tmp_path, monkeypatch):
    import time

    monkeypatch.setattr(files, "_last_change", {})
    docs, desk = tmp_path / "Documents", tmp_path / "Desktop"
    docs.mkdir()
    desk.mkdir()
    (desk / "plan.pdf").write_text("x")
    assert "no recent move" in run(files.undo_file_change())["error"]
    assert run(files.rename_file(str(desk / "plan.pdf"), "budget")) == {"renamed": "plan.pdf", "to": "budget.pdf"}
    assert run(files.undo_file_change()) == {"undone": "renamed", "name": "plan.pdf", "back_in": "Desktop"}
    assert (desk / "plan.pdf").exists() and not (desk / "budget.pdf").exists()
    assert "no recent move" in run(files.undo_file_change())["error"]  # only once

    assert run(files.move_file(str(desk / "plan.pdf"), str(docs)))["moved"] == "plan.pdf"
    (desk / "plan.pdf").write_text("a new one")  # something took its place: never overwrite
    assert "already back" in run(files.undo_file_change())["error"]
    (desk / "plan.pdf").unlink()
    files._last_change["at"] = time.monotonic() - files.UNDO_SECONDS - 1  # too late
    assert "no recent move" in run(files.undo_file_change())["error"]
    assert (docs / "plan.pdf").exists()


def test_largest_files(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "_recent", {"found": [], "last": None})
    root = tmp_path / "Downloads"
    (root / "sub").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "big.iso").write_bytes(b"x" * 3_000_000)
    (root / "sub" / "video.mp4").write_bytes(b"x" * 2_000_000)
    (root / "small.txt").write_bytes(b"x" * 10)
    (root / ".git" / "pack").write_bytes(b"x" * 9_000_000)  # hidden folders are skipped
    out = run(files.largest_files(str(root), count=2))
    assert out["folder"] == "Downloads" and out["total"] == "5 MB"
    assert out["files"] == [{"number": 1, "name": "big.iso", "size": "3 MB", "in": "Downloads"},
                            {"number": 2, "name": "video.mp4", "size": "2 MB", "in": "sub"}]
    assert files._recent["found"][0].name == "big.iso"  # "delete the first one" next
    monkeypatch.setattr(files, "BIG_SCAN_FILES", 1)
    assert "part of it" in run(files.largest_files(str(root)))["note"]
    assert "no folder" in run(files.largest_files(str(tmp_path / "nope")))["error"]


def test_recycle_bin(monkeypatch, windows):
    import subprocess

    from app.tools import _shell

    scripts = []
    state = {"size": "3 112197632"}

    async def ps(script, **kw):
        scripts.append(script)
        if "Clear-RecycleBin" in script:
            state["size"] = "0 0"
            return subprocess.CompletedProcess([], 0, stdout="ok", stderr="")
        return subprocess.CompletedProcess([], 0, stdout=state["size"], stderr="")

    monkeypatch.setattr(_shell, "powershell", ps)
    monkeypatch.setattr(_shell, "is_windows", lambda: True)
    assert run(files.recycle_bin()) == {"items": 3, "size": "107 MB"}
    assert run(files.empty_recycle_bin()) == {"emptied": True, "freed": "107 MB"}
    assert run(files.empty_recycle_bin()) == {"emptied": False, "note": "The Recycle Bin is already empty."}
    assert sum("Clear-RecycleBin" in s for s in scripts) == 1
    tool = {t.name: t for t in files.get_tools()}["empty_recycle_bin"]
    assert tool.confirm and "for good" in tool.confirm
