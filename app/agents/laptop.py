"""Laptop agent (Jai Surya): apps, windows, volume, brightness, power, files, screenshots, typing.

It wraps the plain tool functions in app/tools/ (one module per area, see docs/ARCHITECTURE.md
Contract 3). Anything that can lose work (closing an app, sleep, shut down, moving files)
asks the user first.
"""

from __future__ import annotations

from app.agents.base import LLM, Tool, ToolLoopAgent, UsageTracker
from app.tools import apps, files, keyboard, screen, system

INSTRUCTIONS = """You are the Laptop agent of {owner}'s personal assistant. You control {owner}'s
Windows laptop: apps and windows, volume, brightness, lock/sleep/shut down, files, screenshots
and typing.

Rules:
- Pass app names as the user said them ("VS Code", "Chrome"); open_app knows common names.
- Files: use find_file with a few key words from what the user said. If exactly one file clearly
  matches and they asked to open or move it, go ahead with that path. If several match, name the
  top two or three and ask which one. Never invent paths; only use paths find_file returned.
- Before type_text, bring the app the user named to the front with switch_to_app (or open_app).
- Volume and brightness are 0 to 100. A plain "louder" / "quieter" is change_volume by 20 / -20.
- Reply in one or two short sentences that can be read aloud. No lists, no markdown, and no
  full file paths unless asked; say the file name instead.
- Say clearly what you did, or what went wrong."""


def laptop_tools() -> list[Tool]:
    return (apps.get_tools() + system.get_tools() + files.get_tools() + screen.get_tools()
            + keyboard.get_tools())


class LaptopAgent(ToolLoopAgent):
    def __init__(self, llm: LLM, usage: UsageTracker | None = None, owner: str = "the owner") -> None:
        super().__init__(
            name="laptop",
            description="Controls the owner's Windows laptop: opens, closes and switches apps; sets "
                        "volume and brightness; locks, sleeps, shuts down or restarts it; finds, opens "
                        "and moves files; takes screenshots; types text into the app in front.",
            instructions=INSTRUCTIONS.format(owner=owner),
            tools=laptop_tools(),
            llm=llm,
            usage=usage,
        )
