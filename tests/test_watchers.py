"""Things Jarvis notices on its own: low battery, finished downloads."""

import asyncio

from app.desktop import watchers


def battery(percent, plugged=False, left=None):
    status = {"battery": True, "percent": percent, "plugged_in": plugged, "charging": plugged}
    if left:
        status["time_left"] = left
    return status


def test_battery_warns_once_at_20_and_once_at_10_until_charged():
    readings = iter([battery(37), battery(20, left="40 min"), battery(19), battery(9), battery(8),
                     battery(30, plugged=True), battery(18)])
    watch = watchers.BatteryWatch(read=lambda: next(readings))
    said = [watch.check() for _ in range(7)]
    assert said == [None, "Battery at 20% and not charging, about 40 min left. Plug in the charger soon.", None,
                    "Battery at 9% and not charging. Plug in the charger soon.", None, None,
                    "Battery at 18% and not charging. Plug in the charger soon."]


def test_battery_falling_straight_past_both_levels_warns_once():
    readings = iter([battery(8), battery(7)])
    watch = watchers.BatteryWatch(read=lambda: next(readings))
    assert watch.check().startswith("Battery at 8%") and watch.check() is None


def test_no_battery_or_unknown_says_nothing():
    assert watchers.BatteryWatch(read=lambda: None).check() is None
    assert watchers.BatteryWatch(read=lambda: {"battery": False}).check() is None


def test_download_announced_once_it_stops_growing(tmp_path):
    (tmp_path / "old.pdf").write_bytes(b"x" * 10)  # there before Jarvis started: never announced
    watch = watchers.DownloadsWatch(tmp_path)
    (tmp_path / "movie.mp4.crdownload").write_bytes(b"x" * 5)  # still downloading
    (tmp_path / "report.pdf").write_bytes(b"x" * 100)
    assert watch.check() == []  # first look: size noted
    (tmp_path / "report.pdf").write_bytes(b"x" * 200)
    assert watch.check() == []  # still growing
    assert watch.check() == ["Download finished: report.pdf."]
    assert watch.check() == []  # once only
    (tmp_path / "movie.mp4.crdownload").rename(tmp_path / "movie.mp4")
    assert watch.check() == [] and watch.check() == ["Download finished: movie.mp4."]


def test_watch_loop_announces_in_english(tmp_path):
    heard = []

    class Low:
        def check(self):
            return "Battery at 9% and not charging. Plug in the charger soon."

    async def go():
        task = asyncio.ensure_future(watchers.watch(lambda t, lang: heard.append((t, lang)), battery=Low(),
                                                    downloads=watchers.DownloadsWatch(tmp_path), every=0.01))
        for _ in range(200):  # a busy laptop can be slow to start it
            if heard:
                break
            await asyncio.sleep(0.01)
        task.cancel()

    asyncio.run(go())
    assert heard and heard[0] == ("Battery at 9% and not charging. Plug in the charger soon.", "en-IN")


def test_watchers_are_on_unless_switched_off(monkeypatch):
    monkeypatch.delenv("WATCHERS")
    assert watchers.enabled()
    monkeypatch.setenv("WATCHERS", "off")
    assert not watchers.enabled()
