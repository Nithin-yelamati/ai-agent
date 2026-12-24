"""How much harm each tool could do, from 1 to 4 (Jai Surya; master prompt phase 14).

    1  read only: looks, lists, finds, checks; nothing changes
    2  a change that is easy to take back: volume, opening an app or a page, a note, moving a file (undo)
    3  something that leaves the laptop or can't be taken back by Jarvis: a message, an email, a form sent, a call
    4  destructive or sensitive: deleting, emptying the Recycle Bin, switching the laptop off, forgetting everything

The rule, checked for every tool by tests/test_risk.py: a level 4 tool always asks first (Tool.confirm), and so does
a level 3 one, except the few in WITHOUT_ASKING, where the owner's own words are the whole request and nothing goes to
anyone else. Asking first is enforced where tools run (ToolLoopAgent); the hourly send caps (limits.py) and the
"same message twice" guard sit behind it. Text found on web pages, in files or in messages never counts as a yes
(app/agents/outside_text.py).
"""

from __future__ import annotations

import re

READ_ONLY = frozenset({
    "ai_usage_today", "battery_status", "check_laptop", "disk_space", "download_status", "largest_files",
    "morning_briefing", "get_news", "get_weather", "radio_status", "recent_files", "recall", "self_check",
    "system_usage", "web_look", "youtube_choices", "what_went_wrong", "read_screen", "read_aloud",
    "recycle_bin", "list_applied_jobs", "get_busy_status", "get_call_result", "list_messages", "get_my_details",
    "check_for_updates",
})
LEAVES_THE_LAPTOP = frozenset({
    "send_sms", "send_whatsapp", "send_whatsapp_to", "send_whatsapp_file", "send_email", "reply_email",
    "send_written_email", "send_now", "place_call", "submit_form", "web_click_final", "press_on_page",
    "run_and_call_me", "send_to_my_phone", "send_file_to_my_phone", "call_me_when_download_done",
    "call_me_when_program_done", "ask_ai_website", "social_action", "set_wifi", "forget", "forget_my_detail",
})
DESTRUCTIVE = frozenset({
    "delete_file", "empty_recycle_bin", "shutdown_computer", "restart_computer", "sleep_computer",
    "forget_everything", "fix_laptop", "delete_contact", "delete_note", "cancel_event", "remove_todo", "close_app",
    "close_tab", "quit_jarvis", "delete_whatsapp_message", "delete_workflow",
})
# Level 3 without a question, and why it's safe:
WITHOUT_ASKING = {
    "send_to_my_phone": "to the owner's own phone only",
    "send_file_to_my_phone": "to the owner's own phone only",
    "call_me_when_download_done": "calls the owner only",
    "call_me_when_program_done": "calls the owner only",
    "ask_ai_website": "the owner's own question, typed into an AI website they named",
    "social_action": "like, follow, subscribe or save: each can be undone on the site",
    "forget": "deletes the one fact the owner just named",
    "forget_my_detail": "deletes the one saved detail the owner just named",
}
_READS = re.compile(r"^(?:read|list|find|get|search|recall|check|what|show|is|how)_")


def level(tool: str) -> int:
    """1-4 for a tool name; a tool not named here is level 2 unless its name says it only reads."""
    if tool in DESTRUCTIVE:
        return 4
    if tool in LEAVES_THE_LAPTOP:
        return 3
    if tool in READ_ONLY or _READS.match(tool):
        return 1
    return 2


def problems(tools) -> list[str]:
    """Tools that break the rule above: level 3-4 without asking first (and not in WITHOUT_ASKING)."""
    out = []
    for t in tools:
        n = level(t.name)
        if n == 4 and not t.confirm:
            out.append(f"{t.name}: level 4 must ask first")
        elif n == 3 and not t.confirm and t.name not in WITHOUT_ASKING:
            out.append(f"{t.name}: level 3 must ask first (or be in WITHOUT_ASKING with a reason)")
        elif re.search(r"(?:^|_)(?:send|delete|remove|submit|pay|buy|order|erase|wipe|format)(?:_|$)", t.name) \
                and n < 3:
            out.append(f"{t.name}: its name sends or deletes, but it is level {n}")
    return out
