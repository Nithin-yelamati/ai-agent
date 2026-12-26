# ruff: noqa: E501  (tables of words)
"""Which tools a sentence needs, in English, Telugu and Hindi, and how to use them (Jai Surya).

The laptop's brain has ~150 tools. Sending them all costs ~20,000 tokens a call and makes it choose wrong; sending it to a
second AI (the laptop / daily agent) cost 2-8 more calls: 7.0 s instead of 2.0 s (measured in the log of 18-19 Dec), and
the right tool was in front of the brain for only 62% of the test commands. So each call now gets the few tools its own
words point to (HINTS: plain patterns, no AI, under a millisecond), and only the know-how for those (GUIDES).
"""

from __future__ import annotations

import re

_H: list[tuple[str, str]] = [
    # ---- apps and windows
    (r"\bapps?\b.*\bopen\b|what'?s open|which (?:apps?|windows?)|running|యాప్స్|ఓపెన్ అయి|कौन.*(?:ऐप|खुल)", "list_open_apps switch_to_app"),
    (r"\b(?:window|minimi[sz]e|maximi[sz]e|snap|desktop|task view|side by side)\b|విండో|మినిమైజ్|మాక్సిమైజ్|विंडो|मिनिमाइज|मैक्सिमाइज", "window_control switch_to_app"),
    (r"\btabs?\b|ట్యాబ్|టాబ్|टैब", "tab_control switch_tab_to close_tab browser_control"),
    (r"\bprofiles?\b|google account|@gmail|\bwork (?:account|chrome)|ప్రొఫైల్|प्रोफाइल", "open_browser_profile list_browser_profiles"),
    (r"\bsettings?\b|control panel|device manager|సెట్టింగ్|सेटिंग", "open_settings"),
    # ---- sound, screen, power, radios
    (r"\b(?:volume|sound|loud\w*|quiet\w*|louder|softer)\b|వాల్యూమ్|సౌండ్|శబ్దం|वॉल्यूम|आवाज|आवाज़|साउंड", "set_volume change_volume toggle_mute video_control"),
    (r"\b(?:mute|unmute|silent|silence)\b|మ్యూట్|म्यूट|చప్పుడు|चुप", "toggle_mute video_control"),
    (r"\b(?:bright\w*|dim\w*|dark\w*)\b|బ్రైట్|వెలుతురు|కాంతి|ब्राइट|रोशनी", "set_brightness change_brightness"),
    (r"\b(?:lock|sleep|shut ?down|power off|turn off (?:the |my )?(?:laptop|computer|pc)|restart|reboot|log ?off)\b|లాక్|షట్|రీస్టార్ట్|స్లీప్|ఆఫ్ చే|लॉक|शट|रीस्टार्ट|स्लीप|बंद कर", "lock_screen sleep_computer shutdown_computer restart_computer cancel_shutdown"),
    (r"\bwi-? ?fi\b|airplane|wireless|వైఫై|వై-ఫై|वाई-?फाई|वाईफ़ाई", "set_wifi radio_status"),
    (r"blue ?tooth|బ్లూటూత్|ब्लूटूथ", "set_bluetooth radio_status"),
    (r"\d ?(?:%|percent)|పర్సెంట్|प्रतिशत|परसेंट", "set_volume set_brightness"),
    (r"\b(?:battery|charg\w+|plugged)\b|బ్యాటరీ|ఛార్జ్|बैटरी|चार्ज", "battery_status"),
    (r"\b(?:slow|lag\w*|hang\w*|ram|memory|cpu|heating|hot)\b|స్లో|హ్యాంగ్|స్లోగా|स्लो|धीमा|हैंग", "system_usage check_laptop"),
    (r"\b(?:space|storage|full|free up|disk|drive)\b|స్పేస్|స్టోరేజ్|నిండి|स्पेस|स्टोरेज|जगह", "disk_space largest_files recycle_bin"),
    (r"\b(?:virus\w*|malware|scan|diagnos\w+|problems?|issues?|check (?:my|the) (?:laptop|computer|mic|audio|sound))\b|వైరస్|ప్రాబ్లం|ప్రాబ్లమ్|సమస్య|వైరస్|वायरस|दिक्कत|प्रॉब्लम", "check_laptop scan_for_viruses fix_laptop"),
    (r"\b(?:fix|repair)\b|రిపేర్|ఫిక్స్|ठीक कर", "fix_laptop check_laptop"),
    # ---- files
    (r"\b(?:files?|pdf|docs?|documents?|resume|report|folders?|downloads?|downloaded|pictures|spreadsheet|ppt|excel|photos?)\b|ఫైల్|ఫోల్డర్|డౌన్‌?లోడ్|రెజ్యూమ్|డాక్యుమెంట్|फाइल|फ़ाइल|फोल्डर|फ़ोल्डर|डाउनलोड|रिज्यूमे|दस्तावेज", "find_file open_file list_folder open_folder recent_files"),
    (r"\b(?:open|go to|show)\b.*\b(?:videos?|pictures?|music|desktop|camera roll|screenshots?)\b", "open_folder open_file"),
    (r"\b(?:latest|recent|newest|just (?:saved|downloaded))\b|లేటెస్ట్|రీసెంట్|लेटेस्ट|ताज़ा", "recent_files open_file"),
    (r"\b(?:how many|count)\b|ఎన్ని|कितन", "list_folder list_todos list_reminders"),
    (r"\b(?:move|shift)\b|మూవ్|జరుపు|मूव|ले जाओ", "move_file find_file move_event"),
    (r"\brename\b|పేరు మార్చు|రీనేమ్|नाम बदल|रीनेम", "rename_file find_file"),
    (r"\b(?:delete|remove|erase|trash)\b|డిలీట్|తీసేయ్|తీసెయ్|రిమూవ్|डिलीट|हटा|मिटा", "delete_file clear_typed_text remove_todo delete_note cancel_reminder delete_contact forget delete_whatsapp_message"),
    (r"\b(?:unsend|delete (?:the |that |my )?(?:last )?(?:message|msg|text)|delete (?:it|that) for everyone)\b|మెసేజ్ డిలీట్|मैसेज डिलीट", "delete_whatsapp_message"),
    (r"\b(?:new|make|create)\b.*\bfolder\b|ఫోల్డర్.*(?:క్రియేట్|చెయ్|చేయ|తయారు)|(?:కొత్త|న్యూ).*ఫోల్డర్|(?:नया|नई|न्यू).*फ[ो़]+ल्डर", "new_folder"),
    (r"\b(?:copy|cut|paste|clipboard|duplicate)\b|కాపీ|కట్ చే|పేస్ట్|क्लिपबोर्ड|कॉपी|कट कर|पेस्ट", "press_shortcut copy_file cut_or_copy_file paste_file read_clipboard copy_to_clipboard copy_ai_answer"),
    (r"\brecycle\b|\bbin\b|రీసైకిల్|रीसायकल", "recycle_bin empty_recycle_bin"),
    (r"\b(?:undo|redo|put (?:it|that) back|select all|save)\b|అన్‌?డూ|సేవ్|अनडू|सेव", "press_shortcut undo_file_change save_document"),
    (r"\bdownload\b|డౌన్‌?లోడ్|डाउनलोड", "download_file download_status download_from_page open_folder"),
    (r"\bas a? ?(?:pdf|word)\b|\bpdf\b|save (?:it|this|that) as", "save_document"),
    (r"\b(?:explain|summar\w+|what(?:'s| is| does| are)|read|quiz|questions?|mcqs?|notes? from|revis\w+|compare|check|tell me about|find in)\b.*\b(?:pdf|files?|documents?|docs?|"
     r"resume|report|chapter|unit|page \d+|slides?|ppt|presentation|notes|excel|sheet|book|photo|image|picture|code)\b|\bquiz me\b|\bchapter \w+|"
     r"(?:పీడీఎఫ్|ఫైల్|రెజ్యూమ్|డాక్యుమెంట్|చాప్టర్|నోట్స్|pdf).*(?:వివరించ|చెప్పు|చదువు|సమ్మరీ|ఏముంది)|(?:पीडीएफ|फाइल|फ़ाइल|रिज्यूमे|चैप्टर|नोट्स|pdf).*(?:समझा|बता|पढ़|सारांश|क्या है)",
     "ask_about_file open_file find_file"),
    (r"\b(?:explain|why (?:do|does|is|are)|how (?:do|does)|solve|prove|derive|algorithms?|program|code|function|recursion|complexity|dry run|debug|compare|difference between|"
     r"pros and cons|plan (?:for|to|my)|interview|essay|step by step|hint)\b|వివరించ|తేడా|ఎలా పని|समझा|अंतर|कैसे काम", "think_hard"),
    (r"\b(?:find|which|search|look for|where)\b.*\b(?:about|contain\w*|says?|sentence|with the words?|inside|mention\w*|project|topic)\b|గురించి.*ఫైల్|ఫైల్.*గురించి|के बारे में.*फ[ाा]इल|फ[ाा]इल.*के बारे में",
     "find_in_files find_file open_file"),
    (r"\b(?:click|press|tap|open)\b.*\b(?:icon|gear|dots|arrow|logo|picture|photo|image|symbol|cross|bell|heart|star|(?:red|blue|green|yellow|black|white|grey|gray|orange|purple|big|small|round) \w+)\b", "click_by_look click_on_screen"),
    (r"\b(?:fast|quick|normal|nice|online|laptop|better|different|your) voice\b|\bspeak faster\b|వాయిస్|आवाज़? बदल", "choose_voice"),
    # ---- the screen, the keyboard, buttons
    (r"\b(?:screen ?shots?|screen shot|capture|snip)\b|స్క్రీన్‌?\s?షాట్|स्क्रीन\s?शॉट", "take_screenshot open_file send_whatsapp_file"),
    (r"\bscreen\b|what does (?:this|it) say|(?:this|that) error|స్క్రీన్|స్క్రీను|स्क्रीन", "look_at_screen read_screen read_aloud"),
    (r"\b(?:this|that|the|these|those)\b.*\b(?:error|graph|chart|diagram|icon|image|picture|table|popup|pop-up|window|products?|button|menu|warning|message box|figure|plot)\b|"
     r"\bwhere(?:'s| is)\b.*\b(?:button|icon|menu|option|link|box|setting)\b|what(?:'s| is| am i) (?:this|looking at|that)\b|what do you see|can you see|\bi(?:'m| am) (?:seeing|looking)|"
     r"ఎర్రర్|గ్రాఫ్|ఇది ఏంటి|ఏం కనిపి|एरर|ग्राफ|यह क्या है|ये क्या है|क्या दिख", "look_at_screen read_screen click_on_screen"),
    (r"\b(?:read|reviews?|comments?|messages? (?:on|in))\b|చదువు|చదివి|రివ్యూ|కామెంట్|पढ़|रिव्यू|कमेंट", "read_aloud read_screen social_action read_email read_whatsapp"),
    (r"\b(?:type|typing|write|enter (?:my|the))\b|టైప్|రాయి|రాయండి|टाइप|लिख", "type_text clear_typed_text press_shortcut"),
    (r"\b(?:click|press|tap|hit|button|select|enter|yes|continue|don'?t save|ok button|sign in|log ?in)\b|నొక్కు|నొక్క|క్లిక్|ప్రెస్|ఎంటర్|బటన్|दबा|क्लिक|प्रेस|एंटर|बटन", "click_on_screen press_dialog_button send_now click_on_page press_on_page"),
    (r"\b(?:scroll\w*|page (?:down|up)|go (?:down|up))\b|స్క్రోల్|स्क्रॉल|स्क्रोल", "scroll_window browser_control"),
    (r"\b(?:go )?(?:back|forward)\b|\b(?:reload|refresh|zoom|full ?screen)\b|రిఫ్రెష్|రీలోడ్|వెనక్కి|జూమ్|रिफ्रेश|रीलोड|वापस|पीछे|ज़ूम", "browser_control video_control"),
    (r"\bsearch\b|\bfind .* (?:on|in) (?:amazon|flipkart|youtube)|సెర్చ్|వెతుకు|सर्च|खोज", "search_site web_search"),
    (r"private|incognito", "private_window"), (r"\b(?:control|ctrl|shift|alt|windows key)\b|\bpress f\d", "press_keys press_shortcut"),
    # ---- video, music, social
    (r"\b(?:videos?|movie|trailer|clip|songs?|music|track|pause|resume|play|skip|rewind|forward|seconds? (?:back|ahead)|next|previous|beginning|start over)\b|వీడియో|పాట|ప్లే|పాజ్|మ్యూజిక్|నెక్స్ట్|ముందు|బిగినింగ్|वीडियो|गाना|गाने|प्ले|पॉज़?|चला|अगला|पिछला", "video_control browser_control play_shown_video play_youtube youtube_choices"),
    (r"\b(?:like|unlike|subscribe|unsubscribe|follow|unfollow|share|comments?)\b|లైక్|సబ్‌?స్క్రైబ్|ఫాలో|షేర్|కామెంట్|लाइक|सब्सक्राइब|फॉलो|शेयर|कमेंट", "social_action"),
    (r"\b(?:first|second|third|1st|2nd|3rd|fourth|one on the page)\b|ఫస్ట్|సెకండ్|మొదటి|రెండో|पहला|पहली|दूसरा|दूसरी", "play_shown_video open_file youtube_choices"),
    # ---- AI sites, forms, jobs
    (r"\b(?:chat ?gpt|gemini|claude|copilot|perplexity)\b|చాట్\s?జీపీటీ|जेमिनी|चैट\s?जीपीटी", "ask_ai_website copy_ai_answer save_document"),
    (r"\bforms?\b|ఫామ్|ఫారం|फॉर्म", "open_form_page read_form fill_form submit_form get_my_details"),
    (r"\bmy details\b|\bsave my\b|my (?:phone|address|college|roll|date of birth)|నా వివరాలు|मेरी जानकारी", "save_my_details get_my_details forget_my_detail remember"),
    (r"\bjobs?\b|naukri|linked ?in|indeed|\bappl(?:y|ied)\b|జాబ్|ఉద్యోగ|जॉब|नौकरी", "search_jobs open_job_site list_applied_jobs"),
    (r"\b(?:this|the) page\b|\bon (?:this|the) (?:page|site)\b|పేజీ|पेज", "read_page click_on_page browser_control"),
    # ---- being called when something ends
    (r"\b(?:call|tell|message|notify|let) me (?:when|once|know)\b|\bwatch(?:ing)?\b|\bwhen (?:it|the .+) (?:is done|finish\w*|closes|ends)\b|అయిపోగానే|పూర్తయ్యాక|हो जाए तो|खत्म हो", "call_me_when_download_done call_me_when_program_done run_and_call_me list_watches cancel_watch"),
    # ---- reminders, notes, to-dos, calendar
    (r"\b(?:remind\w*|alarms?|wake me|timer|snooze)\b|గుర్తు|అలార[మం]|రిమైండర్|లేపు|స్నూజ్|याद|अलार्म|रिमाइंडर|जगा", "set_reminder set_alarm list_reminders cancel_reminder snooze_reminder"),
    (r"\bmore minutes\b|again in \d|ఇంకో .*నిమిషాలు|और .*मिनट", "snooze_reminder"),
    (r"\bnotes?\b|jot|నోట్|नोट", "add_note find_notes delete_note"),
    (r"\bto-? ?dos?\b|\b(?:my |the )?(?:list|tasks?)\b|\bbuy\b|టు ?-?డు|టూడూ|లిస్ట్|కొనాలి|टू-?डू|लिस्ट|खरीद", "add_todo list_todos complete_todo remove_todo clear_done_todos"),
    (r"\b(?:done|finished|tick|completed|mark)\b|అయిపోయింది|పూర్తి|हो गया|पूरा", "complete_todo clear_done_todos"),
    (r"\b(?:calendar|meetings?|events?|appointments?|schedule|free (?:today|tomorrow|at)|busy (?:today|tomorrow))\b|క్యాలెండర్|మీటింగ్|షెడ్యూల్|कैलेंडर|मीटिंग|शेड्यूल", "list_events create_event cancel_event move_event"),
    (r"\b(?:weather|rain\w*|temperature|hot outside|cold|umbrella|forecast)\b|వాతావరణం|వాన|వర్షం|ఉష్ణోగ్రత|ఎండ|मौसम|बारिश|तापमान", "get_weather"),
    (r"\b(?:news|headlines)\b|వార్తలు|న్యూస్|समाचार|न्यूज़?|खबर", "get_news"),
    (r"\bbriefing\b|good morning|my day\b|బ్రీఫింగ్|ब्रीफिंग", "morning_briefing"),
    # ---- messages, mail, calls
    (r"\b(?:e-?mails?|g?mail|inbox)\b|మెయిల్|జీమెయిల్|ఇన్‌?బాక్స్|मेल|ईमेल|इनबॉक्स", "write_email list_emails read_email send_email open_email reply_email send_written_email"),
    (r"\bwhats ?app\b|\bchats?\b|వాట్సాప్|వాట్సప్|చాట్|व्हाट्सएप|व्हाट्सऐप|वॉट्सऐप|चैट", "send_whatsapp_to send_whatsapp read_whatsapp open_whatsapp_chat send_whatsapp_file delete_whatsapp_message"),
    (r"\b(?:send|message|text|tell(?! me\b)|reply|forward)\b|పంపు|పంపండి|పంపించ|మెసేజ్|మెస్సేజ్|సెండ్|చెప్పు|भेज|मैसेज|मेसेज|बता", "send_whatsapp_to send_whatsapp send_now send_whatsapp_file send_sms send_to_my_phone read_whatsapp"),
    (r"\b(?:my|the) (?:phone|mobile)\b|telegram|నా ఫోన్|నా మొబైల్|టెలిగ్రామ్|मेरे (?:फोन|फ़ोन|मोबाइल)|टेलीग्राम", "send_to_my_phone send_file_to_my_phone"),
    (r"\b(?:call|phone|ring|dial)\b|కాల్|ఫోన్ చెయ్|ఫోన్ చేయ|कॉल|फ[ो़]+न कर", "place_call find_contact send_sms get_call_result"),
    (r"\b(?:sms|text message)\b|ఎస్ఎంఎస్|एसएमएस", "send_sms"),
    (r"\bbusy\b|బిజీ|बिज़?ी|व्यस्त", "set_busy get_busy_status"),
    (r"\b(?:any(?:one|body)|who)\b.*\b(?:call\w*|messages?)\b|\bleave a message\b|missed call|on the call\b|కాల్ చేశారా|किसने.*(?:कॉल|फोन)", "list_messages get_call_result"),
    (r"^\W*(?:\+?\d[\d\s-]{8,}\d)\W*$", "save_contact send_whatsapp place_call"),
    (r"\bcontacts?\b|\b(?:number|nambar)\b|కాంటాక్ట్|నంబర్|నెంబర్|कॉन्टैक्ट|नंबर|नम्बर", "find_contact save_contact delete_contact"),
    (r"\b(?:when i say|nickname|means|i mean)\b|అంటే|मतलब", "save_nickname remember"),
    # ---- itself
    (r"\b(?:remember|memory|know about me|forget)\b|గుర్తు పెట్టుకో|మర్చిపో|याद रख|भूल", "remember recall forget forget_everything memory_choice export_memory"),
    (r"\b(?:routines?|every (?:day|night|morning|evening|week|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|automatically|at \d+.*(?:call|ask))\b|రొటీన్|ప్రతి రోజ|రోజూ|रूटीन|रोज़?\b|हर रोज", "create_routine list_routines delete_routine suggest_routines run_routine"),
    (r"what did you do|did you (?:send|do|call|open)|activity|ఏం చేశావ్|ఏం చేశావు|పంపావా|क्या किया|भेजा क्या", "recent_activity"),
    (r"\b(?:went wrong|report|log|failed)\b|లాగ్|లాగ్స్|लॉग", "what_went_wrong open_jarvis_log recent_activity"),
    (r"\b(?:check|test) yourself\b|are you (?:working|ok|there)|why can'?t you|నువ్వు బాగానే|तुम ठीक", "self_check"),
    (r"stop listening|don'?t listen|be quiet for|వినకు|मत सुनो", "stop_listening"),
    (r"\bupdates?\b|\bupgrade\b|\bnew version\b|అప్‌?డేట్|अपडेट", "check_for_updates update_jarvis"),
    (r"\bwork ?flows?\b|\b(?:start|set up|open|run) my\b|వర్క్\s?ఫ్లో|वर्कफ़्लो|वर्कफ्लो", "run_workflow create_workflow list_workflows delete_workflow"),
    (r"\b(?:your|jarvis'?s?) (?:window|app|dashboard|panel)\b|\bjarvis (?:window|app|dashboard)\b", "open_jarvis_window"),
    (r"\b(?:invoices?|bills?|receipts?|excel report|spreadsheet|report of)\b|ఇన్వాయిస్|బిల్స్|रसीद|इनवॉइस|रिपोर्ट|రిపోర్ట్",
     "make_report write_email"),
    (r"\b(?:sheet|spreadsheet|excel|csv|xlsx|column|add up|total (?:of|sales|amount)|by month|per month|each customer)\b|"
     r"షీట్|ఎక్సెల్|मासिक|शीट|एक्सेल", "summarize_sheet make_report"),
    (r"\b(?:word file|docx|word document|cover letter|save (?:it|that) as)\b", "save_document"),
    (r"\b(?:resume|cv|cover letter|skills? (?:for|missing)|missing (?:for|skills?)|match (?:this|the) job)\b|రెజ్యూమ్|रिज्यूमे",
     "match_resume_to_job read_page search_jobs rank_jobs save_document"),
    (r"\b(?:jobs?|openings|vacanc\w+)\b.*\b(?:suit|best|match|rank|which)\b|\b(?:best|suitable) jobs?\b", "rank_jobs search_jobs"),
    (r"\b(?:ai|gemini|groq|grok|ollama)\b.*\b(?:usage|used|use|left|limit|quota|requests?)\b|\bhow much ai\b|\bai usage\b|"
     r"\b(?:requests?|quota) (?:left|remaining)\b|ఏఐ ఎంత|एआई कितना", "ai_usage_today"),
    (r"\b(?:quit|exit|close|shut down) (?:yourself|jarvis)\b", "quit_jarvis"),
    (r"\b(?:restart|reload|reboot|refresh) (?:yourself|jarvis)\b", "restart_jarvis"),
]
HINTS: list[tuple[re.Pattern, tuple[str, ...]]] = [(re.compile(p, re.I), tuple(t.split())) for p, t in _H]

# In these windows, what is said is usually about them, whatever the words.
IN_WINDOW = {"whatsapp": ("type_text", "send_now", "send_whatsapp_to", "send_whatsapp_file", "read_whatsapp", "scroll_window",
                          "clear_typed_text")}


def hinted(text: str, working_in: str = "") -> list[str]:
    """The tools these words point to, the most pointed-to first."""
    text, score = (text or "").replace("\u200c", ""), {}
    for n, (pattern, tools) in enumerate(HINTS):
        if pattern.search(text):
            for place, tool in enumerate(tools):
                score[tool] = score.get(tool, 0) + 10 - place + (n == 0)
    for place, tool in enumerate(next((t for w, t in IN_WINDOW.items() if w in working_in.lower()), ())):
        score[tool] = score.get(tool, 0) + 4 - 0.1 * place
    return sorted(score, key=lambda t: -score[t])


# A job of many steps with its own long instructions: the only thing a second AI is still asked for.
LONG_JOB = re.compile(
    r"\bappl(?:y|ying)\b|\bapplication\b|\bsign ?up\b|\bregister\b|\bfill\b.*\bform\b|\bform\b.*\bfill\b|naukri|అప్లై|ఫామ్.*నింపు|अप्लाई|फॉर्म भर", re.I)

# ---- how to use them: added to the instructions only when one of these tools is shown ------------------------------------

GUIDES: list[tuple[str, str]] = [
    ("open_browser_profile list_browser_profiles",
     "A browser profile or Google account (\"Chrome with the Surya profile\", \"my suryakunchala0505 account\") is open_browser_profile, never open_app or open_website. Pass the name or email as said, spoken digits as digits, and the site if one was asked for. Several match: read them out and ask which."),
    ("find_file open_file list_folder recent_files move_file rename_file copy_file delete_file new_folder cut_or_copy_file paste_file",
     "Files: never invent a path; use one a tool gave, or the owner's words (\"it\", \"the second one\", \"the last screenshot\"). One clear match: go ahead. Several: name two or three and ask. \"What's in / how many files in\" a folder is list_folder; showing it is open_folder. \"Cut / copy this file ... paste it in documents\" is cut_or_copy_file then paste_file; \"move X to Y\" is move_file; text inside an app is press_shortcut. Undo a move or rename: undo_file_change."),
    ("press_shortcut save_document",
     "\"Save this file / the file on the screen\" is press_shortcut save, never find_file. \"Save the answer as a PDF\" is save_document with no text."),
    ("click_on_screen type_text send_now press_dialog_button social_action",
     "On screen: click_on_screen the words that can be seen (a box, a link, a button), then type_text, then send_now with the button's words or Enter (it asks first). Bring a named app to the front with switch_to_app before typing. \"Click yes / continue / don't save\" is press_dialog_button. Type and post only the owner's own words; if they said none, ask for them. Like, subscribe, follow, share, comments: social_action, and say what it answered."),
    ("video_control browser_control play_shown_video youtube_choices",
     "What is playing: video_control (pause, forward, back, restart, mute, its volume). Pages and tabs: browser_control. \"Play the second video on the page\" is play_shown_video, never play_youtube. After a YouTube request, \"play the second one\" is play_youtube with result=2; \"another one\" is play_youtube with no query. Actors or a singer but no song: youtube_choices, then ask which."),
    ("scroll_window", "Scrolling an app that isn't a browser (WhatsApp, File Explorer, Settings) is scroll_window, in the window in front; never switch windows to scroll."),
    ("look_at_screen",
     "About what is seen now (an error, graph, diagram, icon, \"what is this\", \"where is the button\"): look_at_screen with the whole question, and say its summary as it is. Only when asked; never to check your own work. \"Click the blue button\": look_at_screen for its words, then click_on_screen. No words on it (an icon, \"the blue button\"): click_by_look."),
    ("ask_about_file think_hard",
     "What is inside a file: ask_about_file with the whole question (leave file empty for the one just opened; in a quiz pass their answer and that it goes on). A hard question with no file: think_hard. Say the summary it gives as it is. If longer_answer is kept, you may offer to save it as a PDF (save_document with no text)."),
    ("read_aloud read_screen", "Never say what a page, comments, reviews or messages say without reading them first: read_aloud (what, pages) or read_screen; then read them out as they are, who said what."),
    ("ask_ai_website", "\"Ask ChatGPT ...\": ask_ai_website with a prompt you write yourself from everything the owner said (who it's for, length, tone, language, the details given); add no facts. \"This\" means what's on screen: read_screen first. Afterwards say a short answer, or type / save it where asked; copy_ai_answer copies it."),
    ("open_form_page fill_form read_form submit_form", "Web forms: open_form_page with the link, get_my_details, fill_form with everything known in one call, then say what is still needed. Never passwords, OTPs or card details: the owner types those. submit_form only when asked."),
    ("search_jobs list_applied_jobs open_job_site", "Jobs: search_jobs, then say the top three (title, company, place) and ask which. Applying is ask_laptop_agent."),
    ("call_me_when_download_done call_me_when_program_done run_and_call_me", "\"Call me when it's done\": call_me_when_download_done for downloads, call_me_when_program_done for a running program, run_and_call_me to run a command. \"Just message me\" is call=false."),
    ("set_reminder set_alarm cancel_reminder snooze_reminder create_event move_event complete_todo remove_todo",
     "Times as said (\"17:30\", \"9 at night\"); the day as today, tomorrow, a weekday or a date; \"in 20 minutes\" is in_minutes. \"Cancel it\", \"the second one\": pass those words, the tools know which. \"Five more minutes\" is snooze_reminder. \"Take X off my list\" is remove_todo; \"I did X\" is complete_todo."),
    ("list_emails read_email open_email send_email reply_email write_email",
     "Email: list_emails, then read_email for the one asked about; \"open / show that mail\" is open_email (pass \"2\", or nothing for the one just talked about; don't list again). A new email: send_email needs a full address; the words come from the owner. If Google isn't connected or they want to see it first: write_email (opens it unsent), read it back, then send_written_email. Say Google isn't connected only when a tool's error says so."),
    ("send_whatsapp_to send_whatsapp read_whatsapp send_whatsapp_file",
     "WhatsApp: send_whatsapp_to with the whole name as said (send_whatsapp for a number in known_contacts). No words given: ask \"What should I send?\"; never make them up. A screenshot, photo, video or document: send_whatsapp_file, never its path as a message. \"What did Ravi say\": read_whatsapp, then the last few messages, who said what. browser only if one was named."),
    ("place_call", "Calls: place_call with the number (known_contacts or find_contact) and exactly what to ask or say. At a later time: create_routine."),
    ("create_routine list_routines",
     "Routines: things to do by themselves at a set time or on set days (\"every night at 10 close everything\"): create_routine with every step in one full instruction. A call to someone else later (\"call Ravi at 6 and ask if he's free\") is a one-off routine with days today, tomorrow or YYYY-MM-DD and the person's name, number and words in the steps; don't call now. A plain reminder or \"call me at ...\" is set_reminder / set_alarm."),
    ("check_laptop fix_laptop", "Laptop check: say check_laptop's summary as it is; it ends with what it can fix."),
    ("system_usage disk_space largest_files recycle_bin", "Slow: system_usage. Space: disk_space, then offer largest_files and recycle_bin. Never close an app or delete a file the owner didn't name."),
    ("recent_activity", "\"What did you do / did you send it\": recent_activity, never from memory."),
]
_GUIDES = [(frozenset(tools.split()), text) for tools, text in GUIDES]


def guides(shown: set[str]) -> str:
    """The know-how for the tools on show, '' for none."""
    texts = [text for tools, text in _GUIDES if tools & shown]
    return "\n\nFor the tools you have now:\n" + "\n".join(f"- {t}" for t in texts) if texts else ""
