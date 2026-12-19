# ruff: noqa: E501  (patterns)
"""How "check my laptop", "any virus?", "open sound settings"... are said (offline.py uses them; app/tools/diagnostics.py
does the work)."""

CHECK_ALL = (
    r"(?:(?:is|are) there )?any (?:problems?|issues?|errors?)(?: (?:in|with|on) (?:my |the |this )?(?:laptop|computer|pc|system))?|"
    r"(?:check|do|start) (?:the |my )?diagnostics?|"
    r"(?:run |start |do )?(?:a |the |full |complete )*(?:diagnostics?|diagnosis)(?: test| check)?(?: (?:on|of|for) (?:my |the |this )?"
        r"(?P<part>laptop|computer|pc|system|audio|apps|files|drives))?|"
        r"(?:check|diagnose|test|scan)(?: up)?(?: on)? (?:my |the |this )(?:whole |entire )?(?:laptop|computer|pc|system|device)"
        r"(?: for (?:any )?(?:problems?|issues?|errors?))?|"
        r"(?:is|are) (?:there )?(?:anything wrong|any (?:problems?|issues?)|something wrong) (?:with|in|on) (?:my |the |this )?(?:laptop|computer|pc|system)")
CHECK_PART = (
    r"(?:check|diagnose|test|check for (?:any )?(?:problems?|issues?|errors?) (?:in|with|on))(?: up)?(?: on)? (?:my |the |all |if )*"
        r"(?P<part>(?:audio|sound|speakers?|headphones?|headset|mic(?:rophone)?|apps|programs|command prompt|cmd|powershell|drivers?|devices|hardware|"
        r"files|folders|disks?|drives?|hard disk|storage|security|antivirus|firewall|updates|internet connection)(?: (?:and|inputs?|outputs?|folders|files|the|problems?))*)"
        r"(?: for (?:any )?(?:problems?|issues?|errors?))?")
ANY_PROBLEM = (
    r"(?:is|are) (?:there )?any (?:problems?|issues?|errors?) (?:with|in|on) (?:my |the |this )?"
        r"(?P<part>audio|sound|speakers?|headphones?|mic(?:rophone)?|apps|programs|command prompt|cmd|drivers?|devices|files|folders|drives?|disk|storage)")
ANY_VIRUS = (
    r"(?:do i have|is there|are there|check for|have i got|any) (?:a |any )?(?P<part>virus(?:es)?|malware)(?: (?:on|in) (?:my |the |this )?(?:laptop|computer|pc|system))?")
SCAN = (
    r"(?:(?:scan|run a scan|search)(?: (?:my |the |this )?(?:laptop|computer|pc|system))? for (?:any )?(?:virus(?:es)?|malware)|"
        r"(?:run|start|do) (?:a |the )?(?:quick )?(?:virus|antivirus|malware|security) scan|scan (?:my )?(?P<folder>downloads|desktop|documents|pictures)"
        r"(?: folder)?(?: for (?:any )?(?:virus(?:es)?|malware))?)(?: (?:on|in) (?:my |the |this )?(?:laptop|computer|pc))?")
SETTINGS = (
    r"(?:open|show|go to)(?: me)? (?:the |my )?(?:(?P<page>(?:[a-z-]+ ){0,3})settings(?: page)?|(?P<tool>device manager|control panel|disk cleanup|"
        r"windows security|windows update|event viewer|volume mixer))")
