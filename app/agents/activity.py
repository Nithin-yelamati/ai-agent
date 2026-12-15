"""What the assistant did, kept on this laptop (Jai Surya): an audit trail the owner can ask about.

Every tool call is one line in <data dir>/activity.jsonl: when, which agent and tool, a short summary
of its arguments (secrets hidden, card / Aadhaar numbers masked, long text cut) and whether it worked.
"What did you do today?" reads it back (recent_activity). Only the newest MAX_LINES are kept.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta
from typing import Any

log = logging.getLogger(__name__)

MAX_LINES = 2000
ARG_CHARS = 60
_lock = threading.Lock()

# Reading and looking around: not "something I did" when the owner asks what happened.
READ_ONLY_PREFIXES = ("read_", "list_", "get_", "find_", "recent_", "search_", "web_look", "youtube_choices",
                      "download_status", "radio_status", "battery_status", "disk_space", "system_usage", "recall",
                      "self_check")
INTERNAL = {"find_tool", "run_tool", "recent_activity"}


def _path():
    from app.tools._shell import data_dir

    return data_dir() / "activity.jsonl"


def _short(value: Any) -> str:
    from app.agents.privacy import mask_text
    from app.desktop.redact import redact

    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = redact(mask_text(" ".join(text.split())))
    return text if len(text) <= ARG_CHARS else text[:ARG_CHARS - 1] + "…"


def record(agent: str, tool: str, args: dict, result: Any, now: datetime | None = None) -> None:
    """Add one line. Never raises: the activity log must not break a tool call."""
    if tool in INTERNAL:
        return
    try:
        ok = not (isinstance(result, dict) and "error" in result)
        line = {"when": (now or datetime.now()).isoformat(timespec="seconds"), "agent": agent, "tool": tool,
                "args": {k: _short(v) for k, v in (args or {}).items()}, "ok": ok}
        if not ok:
            line["error"] = _short(result.get("error"))
        path = _path()
        with _lock:
            from app.tools import sealed

            with path.open("a", encoding="utf-8") as f:  # one sealed line per entry: appends stay cheap
                f.write(sealed.seal(json.dumps(line, ensure_ascii=False)) + "\n")
            _trim(path)
    except Exception:
        log.debug("couldn't write the activity log", exc_info=True)


def _trim(path) -> None:
    if path.stat().st_size < MAX_LINES * 100:  # cheap check before reading the file (lines are 100+ bytes)
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) > MAX_LINES:
        path.write_text("\n".join(lines[-MAX_LINES:]) + "\n", encoding="utf-8")


def entries(since: datetime) -> list[dict]:
    try:
        lines = _path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    from app.tools import sealed

    out = []
    for raw in lines:
        try:
            item = json.loads(sealed.unseal(raw))
        except ValueError:  # damaged, or sealed by another Windows account
            continue
        if item.get("when", "") >= since.isoformat(timespec="seconds"):
            out.append(item)
    return out


def is_action(tool: str) -> bool:
    return not tool.startswith(READ_ONLY_PREFIXES)


async def recent_activity(hours: float = 24, include_reading: bool = False) -> dict:
    """What the assistant did lately, newest first: actions only unless include_reading."""
    hours = min(max(float(hours or 24), 0.1), 24 * 30)
    items = entries(datetime.now() - timedelta(hours=hours))
    done = [i for i in items if include_reading or is_action(i.get("tool", ""))]
    if not done:
        return {"activity": [], "note": f"I didn't do anything in the last {hours:g} hours."}
    out = []
    for i in reversed(done[-MAX_SHOWN:]):
        item = {"when": i["when"].replace("T", " ")[:16], "tool": i["tool"], "worked": i.get("ok", True)}
        if i.get("args"):
            item["details"] = i["args"]
        if not i.get("ok", True):
            item["problem"] = i.get("error", "")
        out.append(item)
    return {"activity": out, "total": len(done), "shown": len(out)}


MAX_SHOWN = 15


def get_tools() -> list:
    from app.agents.base import Tool, params

    return [Tool("recent_activity",
                 "What the assistant itself did lately, from its own log on this laptop: 'what did you do today?', "
                 "'did you send that message?', 'what happened while I was away?'. Actions only, unless "
                 "include_reading.",
                 params([], hours={"type": "number", "description": "how far back, default 24"},
                        include_reading={"type": "boolean"}),
                 recent_activity)]
