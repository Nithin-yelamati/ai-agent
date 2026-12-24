# Tool inventory

Every tool the AI brain can use, by module (made from the code: `get_tools()` in `app/tools/`). **Group** is one of the ten groups in `app/agents/groups.py`; **Risk** is its level in `app/agents/risk.py` (1 read only, 2 easy to take back, 3 leaves the laptop, 4 destructive); "Asks first" means it never runs without a clear yes. Memory, contact and routine tools are in `app/brain/` (memory.py, routines.py), calls and SMS in `app/agents/communication.py`.

No two tools share a name. The most similar descriptions (shutdown and restart, volume and brightness) are different tools on purpose.

### ai_sites

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `ask_ai_website` | research | 3 |  | Ask ChatGPT, Gemini, Claude, Copilot, Perplexity, DeepSeek or Grok on its website (in the assistant's own browser window) and get the answer back as text,... |
| `copy_ai_answer` | research | 2 |  | Copy the last answer from ChatGPT / Gemini / another AI site to the clipboard ('copy it', 'copy the letter'), so the owner can paste it anywhere |

### apps

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `close_app` | desktop | 4 | yes | Close a running application by name, e.g. 'Chrome' |
| `list_open_apps` | desktop | 1 |  | List the apps that have a window open right now, with their window titles |
| `open_app` | desktop | 2 |  | Open (start) an application by name, e.g. 'VS Code', 'Chrome', 'Notepad', 'Spotify', 'Settings' |
| `switch_to_app` | desktop | 2 |  | Bring an already open app or window to the front, e.g. 'Chrome', 'WhatsApp', or a word from the window title |

### briefing

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `get_news` | research | 1 |  | Latest news headlines, optionally about a topic, e.g. 'cricket', 'Hyderabad', 'AI' |
| `get_weather` | research | 1 |  | Current weather and today's forecast for a city (default: the owner's home city); day='tomorrow' for tomorrow's forecast ('will it rain tomorrow?') |
| `morning_briefing` | research | 1 |  | Everything for a morning briefing in one go: weather, top headlines, today's reminders, open to-dos, and today's calendar and unread email if Google is... |

### browser

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `browser_control` | browser | 2 |  | Control the owner's own browser and media: tabs (new_tab, close_tab, reopen_closed_tab, next_tab, previous_tab, go_to_tab with number, last_tab) and pages... |
| `list_browser_profiles` | browser | 1 |  | List the profiles of Chrome, Brave or Edge, and the one in use |
| `open_browser_profile` | browser | 2 |  | Open Chrome, Brave or Edge in one of its profiles ('open Chrome with my Work profile', 'use the Surya profile'), optionally at a site |
| `open_website` | browser | 2 |  | Open a website by its address ('github.com', 'irctc.co.in') or a well-known name ('Gmail', 'YouTube', 'Instagram', 'Google Drive') |
| `play_shown_video` | browser | 2 |  | Play a video that is shown on the page in the browser, by its place: 'play the second video', 'open the first result', 'the third one on the home page'... |
| `play_youtube` | browser | 2 |  | Play a song or video on YouTube in the browser, e.g. 'Naatu Naatu song' |
| `private_window` | browser | 2 |  | Open a new private / incognito window in the browser |
| `search_site` | browser | 1 |  | Search inside a website: YouTube, Amazon, Flipkart, Meesho, Wikipedia, GitHub, Netflix, Google Maps ('search Moto G60 on Flipkart', 'search for video songs... |
| `video_control` | browser | 2 |  | The video playing in front (YouTube, any site, VLC, Media Player): rewind or forward some seconds ('go back 10 seconds', 'rewind', 'skip ahead 30 seconds'),... |
| `web_search` | browser | 2 |  | Search Google in the browser, e.g. 'cheap flights to Delhi' |
| `youtube_choices` | browser | 1 |  | List the top YouTube results' titles without playing anything |

### career

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `match_resume_to_job` | career | 2 |  | How well the owner's resume fits a job: the skills the job asks for that the resume has, the ones it's missing, a match percent and the years asked ('does... |

### diagnostics

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `check_laptop` | computer doctor | 1 |  | Diagnose this laptop and say what's wrong and what to do: 'check my laptop', 'run diagnostics', 'any viruses?', 'is my audio / microphone working', 'any... |
| `fix_laptop` | computer doctor | 4 | yes | Fix what check_laptop found, after the owner's yes ('fix the problems', 'repair it'): unmute, update virus definitions, close a frozen app, refresh the... |
| `open_settings` | desktop | 2 |  | Open a page of Windows Settings or a Windows tool so the owner can change it: sound, microphone, bluetooth, wifi, display, battery, storage, apps, startup... |
| `scan_for_viruses` | computer doctor | 2 |  | Start a Windows Defender virus scan in the background ('scan for viruses', 'scan my downloads'); Jarvis says the result when it's finished |

### dialogs

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `press_dialog_button` | desktop | 2 |  | Press a button in the dialog or window in front: Yes, No, OK, Cancel, Continue, Don't Save, Save, Allow, Deny, Next, Back, Finish, Install, Retry, Skip,... |

### documents

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `save_document` | document | 2 |  | Save text as a PDF (or .txt) file, in Documents unless another folder is named: 'save it as a PDF', 'make a PDF of the letter' |

### downloads

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `download_file` | browser | 2 |  | Download a file from a link into the owner's Downloads folder: a PDF, ZIP, APK, installer, video or photo file |
| `download_from_page` | browser | 2 |  | Click the download link on the page in the assistant's own browser window and save the file in Downloads, e.g. the PDF or file ChatGPT just made ('download it') |
| `download_status` | browser | 1 |  | How the downloads started by download_file are going ('is it downloaded?') |

### files

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `copy_file` | document | 2 |  | Copy a file or folder into another folder (a copy stays where it was) |
| `cut_or_copy_file` | document | 2 |  | 'Cut this file' (cut=true) or 'copy the report' (cut=false): remembers it so paste_file can put it in another folder |
| `delete_file` | document | 4 | yes | Delete a file or folder to the Recycle Bin (it can be restored) |
| `empty_recycle_bin` | document | 4 | yes | Empty the Recycle Bin for good, to free disk space |
| `find_file` | document | 1 |  | Search the owner's folders for files or folders by name, e.g. query 'resume pdf' or 'project report' |
| `largest_files` | document | 1 |  | The biggest files in a folder and its sub-folders, largest first, with the folder's total size ('what's taking space in Downloads?', 'my disk is full') |
| `list_folder` | document | 1 |  | List what's in a folder (sub-folders first, then the newest files) and how many files and folders it has: 'what's in my documents', 'how many files are in... |
| `move_file` | document | 2 | yes | Move a file or folder into another folder, e.g. into 'documents' |
| `new_folder` | document | 2 |  | Make a new folder, on the desktop unless another folder is named |
| `open_file` | document | 2 |  | Open a file or folder with its usual app, e.g. a PDF, photo, document, or 'downloads' |
| `open_folder` | document | 2 |  | Open a folder in File Explorer: Downloads, Documents, Desktop, Pictures, or any folder by name ('open downloads', 'open the invoices folder') |
| `paste_file` | document | 2 |  | Paste the file cut or copied with cut_or_copy_file into a folder ('paste it in documents') |
| `recent_files` | document | 1 |  | The newest files in a folder, newest first: 'my latest download', 'what did I just save on the desktop' |
| `recycle_bin` | document | 1 |  | How many files are in the Recycle Bin and how much space they take |
| `rename_file` | document | 2 | yes | Rename a file or folder |
| `undo_file_change` | document | 2 |  | Undo the last move, rename or new folder the assistant did ('undo that', 'put it back'), within 10 minutes |

### forms

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `click_on_page` | browser | 2 |  | Click a button, link, tab or job on the page in the assistant's browser, by its words or id from read_page: 'Login', 'Continue with Google', 'Next',... |
| `fill_form` | browser | 2 |  | Fill several fields at once on the page in the assistant's browser |
| `forget_my_detail` | browser | 3 |  | Delete one saved detail, e.g. 'address' |
| `get_my_details` | browser | 1 |  | The owner's saved details for forms: name, email, phone, address, date of birth, etc., plus 'remembered': things the owner asked you to remember that a form... |
| `open_form_page` | browser | 2 |  | Open a web page with a form in the assistant's own browser window and list its fields (id, label, type, options, required) |
| `press_on_page` | browser | 3 | yes | Press a button that sends something on the page in the assistant's browser: 'Apply', 'Easy Apply', 'Submit application', 'Register', 'Sign up' |
| `read_form` | browser | 1 |  | List the form fields on the page currently open in the assistant's browser (after the owner navigated, logged in, or moved to the next page of a form) |
| `read_page` | browser | 1 |  | What the page in the assistant's browser says and what can be clicked on it (job lists, buttons, links, an Easy Apply popup), with ids for click_on_page |
| `save_my_details` | browser | 2 |  | Save one of the owner's details for future forms, e.g. name='email', value='me@example.com', or answers job forms ask (notice_period, expected_salary,... |
| `submit_form` | browser | 3 | yes | Press the form's submit / next button in the assistant's browser and report what the page says |

### google

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `cancel_event` | productivity | 4 | yes | Delete an event from the owner's Google Calendar: 'it' (the one just added), 'the second one' (as list_events read them out), or words from its title ('the... |
| `create_event` | productivity | 2 |  | Add an event to the owner's Google Calendar, e.g. 'meeting at 4 pm tomorrow for 30 minutes' |
| `list_emails` | communication | 1 |  | List emails in the owner's Gmail inbox (unread by default), with sender, subject and id |
| `list_events` | productivity | 1 |  | Read the owner's Google Calendar for a day (default today) |
| `move_event` | productivity | 2 |  | Move a calendar event to a new time (and day), keeping its length: 'move it to 5 pm', 'push the standup to tomorrow 11' |
| `open_email` | communication | 2 |  | Open one email in Gmail in the browser so the owner sees it on screen ('open that mail', 'show me the second one') |
| `read_email` | communication | 1 |  | Read one email's text so it can be summarised or read out |
| `reply_email` | communication | 3 | yes | Reply to an email (by id or number from list_emails) with the owner's words |
| `send_email` | communication | 3 | yes | Write and send a new email from the owner's Gmail |
| `send_written_email` | communication | 3 | yes | Send the email write_email just opened (presses Send in that Gmail window) |
| `write_email` | communication | 2 |  | Write a new email in Gmail in the owner's browser, filled in and shown on screen, without sending it |

### health

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `self_check` | computer doctor | 1 |  | Check that Jarvis itself works: microphone, internet, the Gemini and Deepgram keys, offline listening, the Gmail/Calendar sign-in and the hourly send limits... |

### jarvis_self

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `ai_usage_today` | computer doctor | 1 |  | How much AI Jarvis used today (or another day): requests per provider (Gemini, Groq...) and how many are left of a free daily limit ('how much AI did you... |
| `choose_voice` | desktop | 2 |  | Jarvis's own voice: the fast one made on the laptop (starts at once) or the normal one from the internet ('use the fast voice', 'speak in your normal voice') |
| `open_jarvis_log` | computer doctor | 2 |  | Open Jarvis's own log file ('open your log', 'show me the Jarvis log') |
| `quit_jarvis` | desktop | 4 | yes | Close Jarvis completely ('quit Jarvis', 'close yourself') |
| `stop_listening` | desktop | 2 |  | Stop listening for the wake word for some minutes: 'mute yourself', 'stop listening', 'don't listen for 20 minutes', 'be quiet for a while' |
| `what_went_wrong` | computer doctor | 1 |  | Jarvis's own day from its log: how many requests, which failed, were slow or got no answer ('what went wrong today', 'how did you do yesterday', 'show me... |

### jobs

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `list_applied_jobs` | career | 1 |  | The jobs the assistant pressed Apply / Submit for, newest first ('which jobs did I apply to this week?') |
| `open_job_site` | career | 2 |  | Open Naukri's, LinkedIn's or Indeed's login or sign-up page in the assistant's browser window, with its form fields |
| `search_jobs` | career | 1 |  | Search Naukri, LinkedIn or Indeed for jobs in the assistant's browser window and return the list of jobs on the page (titles to click_on_page) |

### keyboard

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `clear_typed_text` | desktop | 2 |  | Remove what was typed in the app in front and not sent yet ('delete the message', 'remove what you typed', 'clear the box') |
| `copy_to_clipboard` | desktop | 2 |  | Put text on the clipboard, e.g. an answer to paste somewhere else ('copy that answer') |
| `press_keys` | desktop | 2 |  | Press a keyboard shortcut said by its keys ('press control shift n', 'press F5', 'press Windows D') |
| `press_shortcut` | desktop | 2 |  | Press a common shortcut in the app in front: copy, paste, cut, undo, redo, select_all, save, find, escape, or next_field / previous_field (Tab / Shift+Tab,... |
| `read_clipboard` | desktop | 1 |  | Read the text the owner copied ('what did I copy?', 'summarise what I copied', or to move it on) |
| `type_text` | desktop | 2 |  | Type text into the app that is in front, as if typed on the keyboard (any language) |

### notes

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `add_note` | productivity | 2 |  | Save a note the owner dictates, e.g. 'note: the wifi password is on the router' |
| `add_todo` | productivity | 2 |  | Add an item to the owner's to-do list, e.g. 'buy milk' |
| `clear_done_todos` | productivity | 2 |  | Delete the finished (ticked-off) items from the to-do list |
| `complete_todo` | productivity | 2 |  | Tick off a to-do as done, by its id or by words from it, e.g. 'milk' for 'buy milk' |
| `delete_note` | productivity | 4 | yes | Delete a saved note: its id, 'the second one' as find_notes read them out, or 'it' (the note just saved, or the only one found) |
| `find_notes` | productivity | 1 |  | Find saved notes containing some words, newest first; empty query = latest notes |
| `list_todos` | productivity | 1 |  | Read the to-do list (open items; include_done for finished ones too) |
| `remove_todo` | productivity | 4 | yes | Take an item off the to-do list without doing it, by its id, words from it, or 'the second one' as list_todos read them out |

### office

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `make_report` | office | 2 |  | Make an Excel report from the invoices, bills or other files in a folder: one row per file with the invoice number, date and total it says, and the totals... |

### read_files

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `find_in_files` | document | 1 |  | Find files by what is inside them, when the name isn't known: 'find the PDF about machine learning', 'which file has the sentence ...', 'find my kidney... |

### reminders

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `cancel_reminder` | productivity | 2 |  | Cancel a reminder or alarm by its id (from list_reminders), by words from its text ('call Amma'), 'the alarm', 'the second one' as list_reminders read them... |
| `list_reminders` | productivity | 1 |  | List the upcoming reminders and alarms with their ids |
| `set_alarm` | productivity | 2 |  | Set an alarm that rings on the laptop until dismissed, e.g. 'wake me at 6:30 tomorrow' |
| `set_reminder` | productivity | 2 |  | Remind the owner about something at a time: a notification pops up on the laptop and is read aloud, and sent to the phone on Telegram |
| `snooze_reminder` | productivity | 2 |  | Snooze the reminder or alarm that just went off: 'snooze it', 'remind me again in 10 minutes', 'five more minutes' |

### screen

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `click_on_screen` | desktop | 2 |  | Click words you can see on the screen, in any app or web page: a box ('Add a comment', 'Search', 'First name'), a link or a button |
| `read_aloud` | desktop | 1 |  | Read out what's on screen as it is: reviews or ratings (Amazon, Flipkart, Zomato, Swiggy, BookMyShow, Google Maps, the Play Store...), comments (YouTube,... |
| `read_screen` | desktop | 1 |  | Read the text currently on the main screen (OCR), to answer 'what's on my screen?', 'read this error', or to help with what the owner is looking at |
| `send_now` | communication | 3 | yes | Send or post what was just typed: click its button ('Comment', 'Post', 'Send', 'Reply') or press 'Enter' |
| `take_screenshot` | desktop | 2 |  | Take a NEW screenshot (not to open one: 'open the screenshot' is open_file) and save it in Pictures/Screenshots: of the whole screen, just the window in... |

### share

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `send_whatsapp_file` | communication | 3 | yes | Send a file to a WhatsApp chat: a screenshot, photo, video, PDF, any document ('send this screenshot to Daddy', 'send the last video', 'share my resume with... |

### social

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `social_action` | browser | 3 |  | On the video, post or page in front (YouTube, Instagram, Facebook, X, LinkedIn, Reddit, any site): like, unlike, dislike, subscribe, unsubscribe, follow,... |

### system

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `battery_status` | desktop | 1 |  | How much battery is left, whether it's charging, and about how long it lasts ('how much charge do I have?') |
| `cancel_shutdown` | desktop | 2 |  | Cancel a shutdown or restart that hasn't happened yet |
| `change_brightness` | desktop | 2 |  | Make the screen brighter or dimmer by an amount: positive is brighter, negative is dimmer |
| `change_volume` | desktop | 2 |  | Turn the volume up or down by an amount: positive is louder, negative is quieter |
| `disk_space` | computer doctor | 1 |  | Free space on each of the laptop's drives ('how much space is left?', 'is my C drive full?') |
| `lock_screen` | desktop | 2 |  | Lock the laptop (shows the sign-in screen) |
| `radio_status` | desktop | 1 |  | Is Wi-Fi on? Is Bluetooth on? |
| `restart_computer` | desktop | 4 | yes | Restart the laptop in 15 seconds (cancel_shutdown stops it) |
| `set_bluetooth` | desktop | 2 |  | Turn Bluetooth on or off |
| `set_brightness` | desktop | 2 |  | Set the laptop screen brightness from 0 to 100 |
| `set_volume` | desktop | 2 |  | Set the volume to a level from 0 to 100, e.g. 'volume 30' |
| `set_wifi` | desktop | 3 | yes | Turn Wi-Fi on or off |
| `shutdown_computer` | desktop | 4 | yes | Shut down the laptop in 15 seconds (cancel_shutdown stops it) |
| `sleep_computer` | desktop | 4 | yes | Put the laptop to sleep a few seconds from now |
| `system_usage` | computer doctor | 1 |  | How busy the laptop is: processor and memory use, and the apps using the most memory ('why is my laptop slow?', 'what's using my RAM?') |
| `toggle_mute` | desktop | 2 |  | Mute the speakers, or unmute them if they are muted |

### telegram

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `send_file_to_my_phone` | communication | 3 |  | Send a file from the laptop to the owner's own phone (Telegram): a screenshot just taken, a download, a PDF found with find_file |
| `send_to_my_phone` | communication | 3 |  | Send a message to the owner's own phone (Telegram): a note, a link, a list, something to remember on the go |

### web

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `web_back` | browser | 2 |  | Go back to the previous page |
| `web_click` | browser | 2 |  | Click a link, button, tab or menu item |
| `web_click_final` | browser | 3 | yes | Click a final button (pay, place order, send, post, submit, book, delete, confirm) |
| `web_go` | browser | 2 |  | Open a web address in the assistant's browser window and look at the page |
| `web_look` | browser | 1 |  | Look at the current page again (fresh element ids) |
| `web_scroll` | browser | 2 |  | Scroll the page to see more |
| `web_select` | browser | 2 |  | Choose an option in a dropdown |
| `web_type` | browser | 2 |  | Type into a text box |

### whatsapp

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `open_whatsapp_chat` | communication | 2 |  | Open someone's WhatsApp chat by phone NUMBER |
| `read_whatsapp` | communication | 1 |  | Open a contact's or group's WhatsApp chat by name ('open Daddy's chat', 'what did Ravi say on WhatsApp') and return the messages on screen, to read out or... |
| `send_whatsapp` | communication | 3 | yes | Send a WhatsApp message to a phone NUMBER from the laptop's WhatsApp app |
| `send_whatsapp_to` | communication | 3 | yes | Send a WhatsApp message to a contact or group by name, as said (no number needed: WhatsApp's own search finds it), in the WhatsApp app or in WhatsApp Web in... |

### when_done

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `call_me_when_download_done` | workflow | 3 |  | Watch the Downloads folder and tell the owner (phone call + Telegram) when the download that's running finishes, e.g. 'call me when the download is done' |
| `call_me_when_program_done` | workflow | 3 |  | Tell the owner (phone call + Telegram) when a running program finishes and closes: a render, an installer, a game, a long export, e.g. 'call me when Blender... |
| `cancel_watch` | workflow | 2 |  | Stop watching something, by its id or words ('the download', 'Blender') |
| `list_watches` | workflow | 1 |  | What Jarvis is watching for the owner right now (downloads, programs, commands) |
| `run_and_call_me` | workflow | 3 | yes | Run a command or script on the laptop and tell the owner (phone call + Telegram) when it finishes, with success or the error, e.g. 'run python train.py in... |

### windows

| Tool | Group | Risk | Asks first | What it does |
|---|---|---|---|---|
| `close_tab` | desktop | 4 | yes | Close the tab in front (browser, File Explorer, Terminal): 'close this tab' |
| `scroll_window` | desktop | 2 |  | Scroll the window in front by a page when it isn't a browser: File Explorer, Settings, a document |
| `switch_tab_to` | desktop | 2 |  | Go to the browser tab with this name in its title ('switch to the Gmail tab', 'switch tab to YouTube'); an open app with that name if there's no such tab |
| `tab_control` | desktop | 2 |  | Tabs of the window in front (browser, File Explorer, Terminal): 'switch tab' / 'next tab' is next, 'previous tab', 'new tab', 'reopen the closed tab', 'tab... |
| `window_control` | desktop | 2 |  | The window in front and virtual desktops: switch (like Alt+Tab, 'switch window', 'switch back'), minimize, maximize, restore, snap_left, snap_right,... |
