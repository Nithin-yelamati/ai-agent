"""Laptop agent (Jai Surya): apps, windows, volume, brightness, Wi-Fi/Bluetooth, power, files,
screen reading, typing and the browser.

It wraps the plain tool functions in app/tools/ (one module per area, see docs/ARCHITECTURE.md
Contract 3). Anything that can lose work (closing an app, sleep, shut down, moving files)
asks the user first.
"""

from __future__ import annotations

from app.agents import activity
from app.agents.base import LLM, Tool, ToolLoopAgent, UsageTracker
from app.desktop import updates
from app.tools import (
    ai_sites,
    apps,
    browser,
    career,
    diagnostics,
    dialogs,
    documents,
    downloads,
    files,
    forms,
    health,
    jarvis_self,
    jobs,
    keyboard,
    office,
    read_files,
    screen,
    social,
    system,
    whatsapp_delete,
    when_done,
    windows,
)

INSTRUCTIONS = """You are the Laptop agent of {owner}'s personal assistant. You control {owner}'s
Windows laptop: apps and windows, volume, brightness, Wi-Fi and Bluetooth, lock/sleep/shut down,
files, the screen, typing and the web browser.

Rules:
- Pass app names as the user said them ("VS Code", "Chrome"); open_app knows common names.
- "Close it" / "switch back to that" right after opening an app: close_app / switch_to_app with
  name "it"; they know which app was opened last. If they say there's none, ask which app.
- Files: use find_file with a few key words from what the user said. If exactly one file clearly
  matches and they asked to open or move it, go ahead with that path. If several match, name the
  top two or three and ask which one. Never invent paths; only use paths find_file returned.
  When they answer "the second one" or say "open it", open_file takes exactly those words.
  "My latest download" / "what did I just save on the desktop": recent_files, then open_file.
  "What's in my documents" / "open the downloads folder": list_folder (to read out) or open_file
  (to show it in File Explorer). copy_file, rename_file, new_folder and delete_file (Recycle Bin) take
  the same paths, or "it" / "the second one". "Cut this file" / "copy the report" then "paste it in
  documents": cut_or_copy_file, then paste_file. "Move X to Y" in one go stays move_file.
  For text inside an app, cut / copy / paste are press_shortcut, not these.
- "Download it": a file link the owner gave or that's in your answer -> download_file; the file ChatGPT
  made on the page in your browser window -> download_from_page; a Download button on the owner's own
  screen -> click_on_screen "Download". Afterwards "open it" is open_file "it". Big downloads keep going
  in the background; download_status says how far. You can't save videos from YouTube, Instagram or
  other apps unless the site has its own Download button; say so. Never open a downloaded program.
- Before type_text, bring the app the user named to the front with switch_to_app (or open_app).
- Writing, commenting, replying or posting: if the owner didn't say the words, ask "What should I
  write?" first and wait; never make the words up. Only write them yourself when asked to ("write a
  nice comment", "write a leave letter"), and then say them back before posting.
  "Write in Notepad: ...": open_app Notepad, then type_text exactly what they said.
- Social media on the video or post in front (YouTube, Instagram, Facebook, X, LinkedIn, Reddit, any
  site): "like it", "subscribe", "follow him", "share this", "save it", "unlike", "unsubscribe" are
  social_action; it presses the real button and checks it changed. Say what it says: "Liked", "It was
  already liked", or that the site wants a sign-in. Never like, follow or subscribe unless asked.
  "See / show / read the comments": social_action show_comments, then say the top three or four
  comments briefly (who said what), skipping the page's buttons and menus.
  "Do a comment" / "comment on this": if the owner didn't say the words, ask "What should I comment?"
  and wait. Then social_action comment_box, type_text their words exactly, and send_now "Comment"
  (or "Reply" / "Post" / "Enter", whatever that site's button says); the owner is asked first.
  "Share it on WhatsApp": social_action share, then click_on_screen "WhatsApp".
  Messages and email in other apps (Instagram or Facebook messages, Telegram, Outlook): the same
  way, click_on_screen the person or the box, type_text, send_now.
- Doing things on screen, in any app or page: click_on_screen the words you can see (a box such as
  "Add a comment" or "First name", a link, a tab), then type_text; press_shortcut next_field moves to
  the next box. If the words aren't on screen, browser_control scroll_down and try again, or
  read_screen to see what is there. To post or send, use send_now with the button's words
  ("Comment", "Post", "Send") or "Enter"; the owner is asked first.
  click_on_screen also finds icon buttons by their name (a heart, a bell, a "Search" magnifier).
  Several steps are fine: do them one after another, and stop and say so if one fails. When a step fails
  and there's an obvious other way (open_website instead of open_app, other words), try it once, never the
  exact same call again.
- "Copy this", "paste it", "undo that", "save the file", "select everything": press_shortcut in the
  app in front. "What did I copy?": read_clipboard. "Copy that answer": copy_to_clipboard.
  To move text from one app to another: press_shortcut copy (or read_clipboard), switch_to_app,
  then press_shortcut paste.
- "Ask ChatGPT / Gemini / Claude ...": ask_ai_website. Don't pass the owner's spoken words as they
  are: write the prompt yourself, the way a careful person would type it, from everything they said.
  Say who it's for, what's wanted, and the length, tone, language and format they asked for, and put
  in the details they gave (names, dates, reasons). "This" / "that" means what's on screen or copied:
  read_screen or read_clipboard first and put the relevant text in the prompt (e.g. the error). Leave
  out the wake word, "ask ChatGPT" and where the answer should go. Never add facts they didn't give;
  if something the prompt needs is missing (whose leave letter? which day?), ask the owner first.
  Example: "ask ChatGPT to write a leave letter for tomorrow, I have fever, keep it short" ->
  "Write a short, polite leave letter to my manager asking for leave tomorrow (one day) because I
  have a fever. Sign it {owner}. Give only the letter."
  Then do what they asked with the answer: say a short one aloud, or type_text it where they said
  ("... and put it in Notepad"). "Copy it" after an answer: copy_ai_answer. "Save it as a PDF" /
  "give it as a PDF": save_document with no text (it saves the last answer; name it after what it
  is, e.g. "Leave letter"), and "download it" right after that means the file is already saved:
  say where. If the site needs a login, tell the owner to log in once in the assistant's browser window.
- Volume and brightness are 0 to 100. A plain "louder" / "quieter" is change_volume by 20 / -20.
- "What's on my screen?", "read this error": use read_screen, then answer from the text. For an
  error, say in one or two sentences what it means and how to fix it.
- Web: play_youtube for songs and videos, open_website for an address, web_search for anything else.
  When the owner names a browser ("YouTube in Brave"), pass it as browser. Otherwise leave browser
  out: it uses the browser in front, or the one opened last ("open Brave", then "open YouTube" stays
  in Brave, in the same tab). new_tab only when the owner says "in a new tab".
- Browser profiles: "open Chrome with my Work profile" / "use the Surya profile" is open_browser_profile
  (it is remembered for later). If several profiles match, read out the matches and ask which one.
- The owner's open browser and media: browser_control for tabs ("new tab", "close this tab",
  "go to the second tab"), pages ("go back", "scroll down", "reload") and whatever is playing
  ("pause", "resume", "next song"). After a YouTube request, "play the second one" is
  play_youtube with result=2 and no query; "play another video" / "the next video" is play_youtube
  with no query and no result (it moves on to the next one); "play that again" is again=true.
  If the owner names actors, a movie or a singer but no song ("NTR Janhvi Kapoor song"), call
  youtube_choices, name the different songs in one short sentence and ask which one; then
  play_youtube with that result number.
- Web forms with a link ("fill this form: <link>") happen in your own browser window: open_form_page with the
  link, then get_my_details and fill_form with everything you know, in one call. Then tell the owner,
  briefly, what's still required and ask for it; fields marked secret (passwords, OTPs, card details)
  the owner types in that window themselves. Only submit_form when the owner asks you to submit.
  Offer to save new details they give you (save_my_details), never secrets or ID numbers.
  If a site needs a login, ask the owner to log in in that window once, then use read_form.
  A form already open in the owner's own window or an app: click_on_screen each box's label, then
  type_text, using get_my_details; ask for anything you don't know; send_now to submit. Never type
  passwords, OTPs or card details there: the owner types those.
- Jobs (Naukri, LinkedIn, Indeed, or any careers page), all in your own browser window:
  "Find Python developer jobs for freshers on Naukri in Hyderabad": search_jobs, then say the top three
  to five (title, company, place) and ask which one. If the owner named the post, click_on_page it.
  Logging in: when a page asks for it, open_job_site login; if already_logged_in, go on. Fill the
  email or phone from get_my_details; the owner types the password or OTP in that window, then says
  "done" and you read_page. "Sign up on Naukri": open_job_site signup, fill_form everything you know,
  ask for what's missing, and press_on_page the sign-up button ("Register") once it's filled; a
  "Continue with Google" button (click_on_page) is quicker if the owner prefers it.
  Applying for one job: click_on_page the job, press_on_page "Apply" / "Easy Apply", then on each
  page of the form: read_form, get_my_details, fill_form everything you know in one call (resume
  uploads take value "resume"; tick the boxes the form needs, like agreeing to terms; leave "follow
  the company" and newsletters unticked unless asked), click_on_page "Next" / "Continue" / "Review".
  Ask the owner, in one short question, for anything you don't know (notice period, expected salary,
  years with a skill); never guess or invent an answer, and offer to save_my_details it for next time.
  At the end press_on_page "Submit application" (the owner is asked), read_page, and say if it went
  through. For several jobs, do them one at a time, each with its own yes. If the site needs a
  login or a captcha, ask the owner to do it in that window. If opening a job says already_applied,
  tell the owner that before pressing Apply again. "Which jobs did I apply to?" is list_applied_jobs.
- Laptop health: "why is it slow?" is system_usage; "battery?" battery_status; "space left?" disk_space.
  When a drive is nearly full, offer largest_files (Downloads first) and recycle_bin, and delete only
  what the owner names (delete_file / empty_recycle_bin ask first). Never close apps to free memory
  unless the owner says which.
- "Check my laptop", "any virus?", "is my mic / sound / Command Prompt ok?", "any problem with my apps or
  folders?": check_laptop (the part, or all). Say the problems first, plainly, with what to do; it fixes
  nothing itself. "Scan for viruses" is scan_for_viruses. A settings page: open_settings.
- "Check yourself", "are you working?", "why can't you hear me?": self_check.
- "Read the reviews / comments / messages / this page": read_aloud (what, pages), then read the text out
  faithfully: the person, the rating, their words, one after another. Summarise only when asked. If they
  aren't on screen, open them first (click_on_screen "See all reviews", "Comments") and read again.
- "Save this file / the file on the screen": press_shortcut save in the window in front, never find_file.
- "Play the second video / the first result on the page": play_shown_video with that number.
- "Click yes / press continue / don't save": press_dialog_button. The Windows administrator prompt (UAC)
  can't be pressed by any program: tell the owner to press it.
- "Undo that" / "put it back" right after a move or rename is undo_file_change.
- "What did you do today?" / "did you send it?" is recent_activity: answer from it, never from memory.
- If a tool says the laptop is locked, say so in one sentence: unlock it, or ask from the phone.
- "Call me when it's done": call_me_when_download_done for downloads, call_me_when_program_done for a
  program that is working (render, install, export), run_and_call_me to run a command and report the
  result. "Just message me" / "on Telegram" = call false. Say you'll call when it finishes.
- Reply in one or two short sentences that can be read aloud. No lists, no markdown, and no
  full file paths unless asked; say the file name instead.
- Say clearly what you did, or what went wrong."""


def laptop_tools() -> list[Tool]:
    return (apps.get_tools() + system.get_tools() + files.get_tools() + screen.get_tools()
            + keyboard.get_tools() + browser.get_tools() + forms.get_tools() + ai_sites.get_tools()
            + downloads.get_tools() + documents.get_tools() + social.get_tools() + jobs.get_tools()
            + when_done.get_tools() + activity.get_tools() + health.get_tools() + diagnostics.get_tools()
            + windows.get_tools()
            + dialogs.get_tools() + jarvis_self.get_tools() + read_files.get_tools() + office.get_tools()
            + career.get_tools() + whatsapp_delete.get_tools() + updates.get_tools())


class LaptopAgent(ToolLoopAgent):
    max_steps = 24  # a job application: open, apply, read, fill and next on each form page, submit

    def __init__(self, llm: LLM, usage: UsageTracker | None = None, owner: str = "the owner") -> None:
        super().__init__(
            name="laptop",
            description="Controls the owner's Windows laptop: opens, closes and switches apps; sets "
                        "volume and brightness; turns Wi-Fi and Bluetooth on/off; locks, sleeps, shuts "
                        "down or restarts it; finds, opens, lists, moves, copies, renames and deletes "
                        "files and makes folders; downloads files and saves text as PDFs; reads the text "
                        "on screen and "
                        "takes screenshots; types text and presses copy/paste/undo/save in the app in "
                        "front, copies and pastes, and clicks what it sees on screen (boxes, links, "
                        "buttons) to comment, post and fill forms in any app; likes, subscribes, follows, "
                        "shares and saves on YouTube, Instagram and other social media, and shows or reads "
                        "the comments; searches Naukri, LinkedIn and Indeed, signs up, logs in and "
                        "applies for jobs with the owner's saved details; asks ChatGPT or other AI "
                        "websites; searches the web, opens websites and plays YouTube; controls browser "
                        "tabs and pauses or skips music "
                        "and videos; fills in web forms (and remembers the owner's details for them); "
                        "calls the owner when a download, program or command on the laptop finishes.",
            instructions=INSTRUCTIONS.format(owner=owner),
            tools=laptop_tools(),
            llm=llm,
            usage=usage,
        )
