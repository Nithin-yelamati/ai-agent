"""Brain track (Hemanth): LLM orchestration + memory.

Implement the `Brain` protocol from app/contracts.py, then point BRAIN_IMPL at it,
e.g. BRAIN_IMPL=app.brain.agent:AgentBrain
"""

from __future__ import annotations

import importlib

from app.config import Settings


def load_brain(settings: Settings):
    module_name, _, class_name = settings.brain_impl.partition(":")
    cls = getattr(importlib.import_module(module_name), class_name)
    if hasattr(cls, "from_settings"):
        return cls.from_settings(settings)
    return cls()
