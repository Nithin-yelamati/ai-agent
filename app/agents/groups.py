"""The master prompt's ten "agents", as groups of tools inside Jarvis's one brain (Jai Surya; phase 6).

Jarvis has one AI brain that sees only the tools a request's words point to (app/agents/tool_words.py). Ten separate
AI agents would each need their own AI calls, and handing work between them cost 2-8 more calls and about 5 s in Dec
2026 (app/agents/coordinator.py, OWN_HANDS). So each "agent" here is a group: its responsibility, its tools, and the
highest risk level among them (app/agents/risk.py). Every tool is in exactly one group (tests/test_groups.py).

Limits, errors, cancelling and logging are the same for every group because every tool runs through one place
(ToolLoopAgent._execute_one in app/agents/base.py): the argument check, asking first, the hourly send caps and the
"same message twice" guard (limits.py), timeouts, the activity log, and "stop everything". A group never runs a
command of its own making: there is no tool that runs what the AI writes (run_and_call_me runs what the owner said,
and asks first).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Group:
    name: str
    does: str
    tools: frozenset[str]


def _g(name: str, does: str, tools: str) -> Group:
    return Group(name, does, frozenset(tools.split()))


GROUPS = [
    _g("desktop", "apps, windows, tabs, the keyboard, the screen and the laptop's settings",
       "open_app close_app switch_to_app list_open_apps tab_control close_tab switch_tab_to scroll_window "
       "window_control type_text clear_typed_text press_keys press_shortcut read_clipboard copy_to_clipboard "
       "read_screen read_aloud take_screenshot click_on_screen press_dialog_button set_volume change_volume "
       "toggle_mute set_brightness change_brightness lock_screen sleep_computer shutdown_computer restart_computer "
       "cancel_shutdown set_wifi set_bluetooth radio_status battery_status open_settings choose_voice "
       "stop_listening quit_jarvis restart_jarvis open_jarvis_window"),
    _g("browser", "websites, searching, videos, web pages and forms",
       "search_site private_window web_search open_website play_youtube open_browser_profile list_browser_profiles "
       "youtube_choices browser_control play_shown_video video_control web_go web_look web_click web_click_final "
       "web_type web_select web_scroll web_back open_form_page read_form fill_form submit_form read_page "
       "click_on_page press_on_page get_my_details save_my_details forget_my_detail social_action download_file "
       "download_status download_from_page"),
    _g("communication", "WhatsApp, email, messages and calls, always asked first before anything is sent",
       "send_whatsapp open_whatsapp_chat send_whatsapp_to read_whatsapp send_whatsapp_file send_now list_emails "
       "read_email open_email reply_email send_email write_email send_written_email send_to_my_phone "
       "send_file_to_my_phone place_call send_sms set_busy get_busy_status list_messages get_call_result "
       "delete_whatsapp_message"),
    _g("document", "finding, opening, reading and organising files and folders",
       "find_file recent_files open_file move_file recycle_bin empty_recycle_bin largest_files open_folder "
       "list_folder copy_file undo_file_change rename_file new_folder delete_file cut_or_copy_file paste_file "
       "find_in_files save_document"),
    _g("office", "reports from files and sheets, and email drafts for them", "make_report summarize_sheet"),
    _g("career", "jobs: searching, matching the resume, the jobs applied for",
       "search_jobs open_job_site list_applied_jobs match_resume_to_job rank_jobs"),
    _g("computer doctor", "what is wrong with the laptop and fixing it after a yes; Jarvis's own health",
       "check_laptop fix_laptop scan_for_viruses system_usage disk_space self_check what_went_wrong open_jarvis_log "
       "ai_usage_today check_for_updates update_jarvis"),
    _g("research", "news, weather and asking other AIs on their websites",
       "get_weather get_news morning_briefing ask_ai_website copy_ai_answer"),
    _g("productivity", "notes, to-dos, reminders, alarms, the calendar and memory",
       "add_note find_notes delete_note add_todo list_todos complete_todo remove_todo clear_done_todos "
       "snooze_reminder set_reminder set_alarm list_reminders cancel_reminder list_events create_event "
       "cancel_event move_event remember recall forget forget_everything memory_choice export_memory save_contact "
       "find_contact delete_contact save_nickname"),
    _g("workflow", "routines, and telling the owner when long work is done",
       "create_routine list_routines delete_routine suggest_routines run_routine_now recent_activity "
       "create_workflow run_workflow list_workflows delete_workflow "
       "call_me_when_download_done "
       "call_me_when_program_done run_and_call_me list_watches cancel_watch"),
]


def group_of(tool: str) -> str | None:
    return next((g.name for g in GROUPS if tool in g.tools), None)


def highest_risk(group: Group) -> int:
    from app.agents import risk

    return max(risk.level(t) for t in group.tools)
