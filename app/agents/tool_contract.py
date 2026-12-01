"""Contract 3 checker (Hemanth): is a Tool safe to hand to the LLM? See docs/ARCHITECTURE.md.

    from app.agents.tool_contract import check_tools
    assert check_tools(get_tools()) == []      # list of problems, empty = OK

tests/test_tools_contract.py runs this on every module in app/tools/ that has get_tools(),
so CI enforces the contract on every PR.
"""

from __future__ import annotations

import inspect
import re
import string

from app.agents.base import Tool

NAME = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
JSON_TYPES = {"string", "number", "integer", "boolean", "array", "object"}
MAX_TIMEOUT = 120.0


def check_tool(tool: Tool) -> list[str]:
    where = f"tool {tool.name!r}"
    problems: list[str] = []

    if not NAME.match(tool.name or ""):
        problems.append(f"{where}: name must be snake_case, 2-64 chars (e.g. open_app)")
    if len((tool.description or "").strip()) < 15:
        problems.append(f"{where}: description too short; the LLM picks tools only from it")
    if not callable(tool.handler):
        problems.append(f"{where}: handler is not callable")
    if not 0 < tool.timeout <= MAX_TIMEOUT:
        problems.append(f"{where}: timeout must be between 0 and {MAX_TIMEOUT:.0f} seconds")

    schema = tool.parameters
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return problems + [f"{where}: parameters must be a JSON-schema object (use params(...))"]
    props = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(props, dict) or not isinstance(required, list):
        return problems + [f"{where}: properties must be a dict and required a list"]

    for name, prop in props.items():
        if not NAME.match(name):
            problems.append(f"{where}: parameter {name!r} must be snake_case")
        if not isinstance(prop, dict) or prop.get("type") not in JSON_TYPES:
            problems.append(f"{where}: parameter {name!r} needs a JSON type ({', '.join(sorted(JSON_TYPES))})")
        elif prop["type"] == "array" and "items" not in prop:
            problems.append(f"{where}: array parameter {name!r} needs 'items'")
    for name in required:
        if name not in props:
            problems.append(f"{where}: required parameter {name!r} is not in properties")

    if callable(tool.handler):
        problems += _check_signature(where, tool.handler, props, required)

    if tool.confirm is not None:
        fields = {f for _, f, _, _ in string.Formatter().parse(tool.confirm) if f}
        for f in sorted(fields - set(props)):
            problems.append(f"{where}: confirm text uses {{{f}}}, which is not a parameter")
    return problems


def check_tools(tools: list[Tool]) -> list[str]:
    problems: list[str] = []
    seen: set[str] = set()
    for tool in tools:
        if tool.name in seen:
            problems.append(f"tool {tool.name!r}: name used twice")
        seen.add(tool.name)
        problems += check_tool(tool)
    return problems


def _check_signature(where: str, handler, props: dict, required: list) -> list[str]:
    try:
        sig = inspect.signature(handler)
    except (TypeError, ValueError):
        return []
    params = {n: p for n, p in sig.parameters.items()
              if p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)}
    takes_kwargs = any(p.kind is p.VAR_KEYWORD for p in sig.parameters.values())
    problems = []
    for name in props:
        if name not in params and not takes_kwargs:
            problems.append(f"{where}: handler has no argument {name!r}")
    for name, p in params.items():
        if p.default is p.empty and name not in required:
            if name in props:
                problems.append(f"{where}: handler argument {name!r} has no default, so it must be required")
            else:
                problems.append(f"{where}: handler argument {name!r} is not in parameters (the LLM can't fill it)")
    return problems
