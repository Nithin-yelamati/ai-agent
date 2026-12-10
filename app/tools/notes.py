"""Notes and to-dos (Jai Surya), kept in <data dir>/notes.json on the laptop. Works offline."""

from __future__ import annotations

import re
from datetime import datetime

from app.agents.base import Tool, params
from app.tools import _pick
from app.tools._shell import JsonStore, new_id

STORE = JsonStore("notes.json", {"notes": [], "todos": []})
SHOW = 10


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


FILLER = {"the", "a", "an", "my", "one", "item", "to", "do", "todo", "note", "notes", "that", "about", "on", "list"}


def _has_words(text: str, query: str) -> bool:
    """Every word asked for starts a word of the text: "bill" finds "pay bills", "pen" doesn't find "open".
    Filler ("the milk one") is ignored, unless it's all that was said."""
    words = re.findall(r"\w+", text.lower())
    asked = re.findall(r"\w+", query.lower())
    asked = [w for w in asked if w not in FILLER] or asked
    return all(any(w.startswith(a) for w in words) for a in asked)


def _same(a: str, b: str) -> bool:
    """The same to-do said again: case, spaces and punctuation don't matter ("Buy milk." = "buy  milk")."""
    return re.findall(r"\w+", a.lower()) == re.findall(r"\w+", b.lower())


_last_todo: dict[str, str | None] = {"id": None}  # the one just added: "mark it done"


def _which_todos(item: str, open_todos: list[dict], todos: list[dict]) -> list[dict]:
    """The to-dos `item` means: an id, "the second one" (as list_todos read them out), "it" (the one just
    added), or words from it."""
    if hit := [t for t in todos if t["id"] == item]:
        return hit
    if (n := _pick.which_number(item, len(open_todos))) is not None:
        return [open_todos[n - 1]]
    if _pick.position(item) is not None:  # "the fifth one" with three on the list
        return []
    if _pick.is_this_one(item):
        return [t for t in open_todos if t["id"] == _last_todo["id"]]
    return [t for t in open_todos if _has_words(t["text"], item)]


# The notes find_notes read out (ids, in that order) and the one just saved: "delete the second one" / "delete it".
_notes_seen: dict = {"found": [], "last": None}


def _which_note(said: str, notes: list[dict]) -> str | None:
    """The id of the note meant; None when it isn't clear."""
    said = (said or "").strip()
    if any(n["id"] == said for n in notes):
        return said
    found = [i for i in _notes_seen["found"] if any(n["id"] == i for n in notes)]
    if _pick.position(said) is not None:
        n = _pick.which_number(said, len(found))
        return found[n - 1] if n else None
    if _pick.is_this_one(said):
        if len(found) == 1:  # "delete it" right after finding one note
            return found[0]
        return _notes_seen["last"] if not found else None
    return None


async def add_note(text: str) -> dict:
    if not text.strip():
        return {"error": "The note is empty."}
    data = STORE.load()
    note = {"id": new_id(), "text": text.strip(), "date": _today()}
    data["notes"].append(note)
    STORE.save(data)
    _notes_seen["last"] = note["id"]
    return {"saved_note": note["text"], "id": note["id"]}


async def find_notes(query: str = "") -> dict:
    notes = [n for n in STORE.load()["notes"] if _has_words(n["text"], query)]
    notes.reverse()  # newest first
    _notes_seen["found"] = [n["id"] for n in notes[:SHOW]]
    return {"notes": [{"number": k, **n} for k, n in enumerate(notes[:SHOW], 1)], "total": len(notes)}


async def delete_note(note_id: str) -> dict:
    data = STORE.load()
    if (note_id := _which_note(note_id, data["notes"])) is None:
        return {"error": "Which note? Use find_notes, read them out and ask the owner."}
    gone = next(n for n in data["notes"] if n["id"] == note_id)
    data["notes"] = [n for n in data["notes"] if n is not gone]
    STORE.save(data)
    if _notes_seen["last"] == note_id:
        _notes_seen["last"] = None
    return {"deleted": note_id, "note": gone["text"]}


async def add_todo(text: str) -> dict:
    if not text.strip():
        return {"error": "The to-do is empty."}
    data = STORE.load()
    same = next((t for t in data["todos"] if not t["done"] and _same(t["text"], text)), None)
    if same:  # said twice, or the model retried: one entry is enough
        return {"already_on_list": same["text"], "id": same["id"],
                "open_todos": sum(not t["done"] for t in data["todos"])}
    todo = {"id": new_id(), "text": text.strip(), "done": False, "date": _today()}
    data["todos"].append(todo)
    STORE.save(data)
    _last_todo["id"] = todo["id"]
    return {"added_todo": todo["text"], "id": todo["id"],
            "open_todos": sum(not t["done"] for t in data["todos"])}


async def list_todos(include_done: bool = False) -> dict:
    todos = [t for t in STORE.load()["todos"] if include_done or not t["done"]]
    if not include_done:  # the numbers "tick off the second one" goes by
        todos = [{"number": k, **t} for k, t in enumerate(todos, 1)]
    return {"todos": todos[:SHOW * 2], "total": len(todos)}


async def complete_todo(item: str) -> dict:
    """`item` is an id, or words from the to-do ("milk" ticks off "buy milk")."""
    data = STORE.load()
    open_todos = [t for t in data["todos"] if not t["done"]]
    hits = [t for t in _which_todos(item, open_todos, open_todos) if not t["done"]]
    if not hits:
        return {"error": f"No open to-do matches {item!r}."}
    if len(hits) > 1:
        return {"error": "Several to-dos match; which one?", "matches": [t["text"] for t in hits[:5]]}
    hits[0]["done"] = True
    STORE.save(data)
    return {"completed": hits[0]["text"], "open_todos": len(open_todos) - 1}


async def remove_todo(item: str) -> dict:
    """Take a to-do off the list without doing it: by id or words, like complete_todo."""
    data = STORE.load()
    todos = data["todos"]
    hits = _which_todos(item, [t for t in todos if not t["done"]], todos)
    if not hits:
        return {"error": f"No to-do matches {item!r}."}
    if len(hits) > 1:
        return {"error": "Several to-dos match; which one?", "matches": [t["text"] for t in hits[:5]]}
    data["todos"] = [t for t in todos if t is not hits[0]]
    STORE.save(data)
    return {"removed": hits[0]["text"], "open_todos": sum(not t["done"] for t in data["todos"])}


async def clear_done_todos() -> dict:
    data = STORE.load()
    before = len(data["todos"])
    data["todos"] = [t for t in data["todos"] if not t["done"]]
    STORE.save(data)
    return {"cleared": before - len(data["todos"]), "open_todos": len(data["todos"])}


def get_tools() -> list[Tool]:
    return [
        Tool("add_note", "Save a note the owner dictates, e.g. 'note: the wifi password is on the router'.",
             params(["text"], text={"type": "string"}), add_note),
        Tool("find_notes", "Find saved notes containing some words, newest first; empty query = latest notes.",
             params([], query={"type": "string"}), find_notes),
        Tool("delete_note", "Delete a saved note: its id, 'the second one' as find_notes read them out, or "
             "'it' (the note just saved, or the only one found).",
             params(["note_id"], note_id={"type": "string"}), delete_note,
             confirm="Delete that note?"),
        Tool("add_todo", "Add an item to the owner's to-do list, e.g. 'buy milk'.",
             params(["text"], text={"type": "string"}), add_todo),
        Tool("list_todos", "Read the to-do list (open items; include_done for finished ones too).",
             params([], include_done={"type": "boolean"}), list_todos),
        Tool("complete_todo",
             "Tick off a to-do as done, by its id or by words from it, e.g. 'milk' for 'buy milk'. "
             "After list_todos, 'the second one' / 'the last one' works too; 'it' = the one just added.",
             params(["item"], item={"type": "string"}), complete_todo),
        Tool("remove_todo",
             "Take an item off the to-do list without doing it, by its id, words from it, or 'the second "
             "one' as list_todos read them out.",
             params(["item"], item={"type": "string"}), remove_todo,
             confirm="Remove {item} from your to-do list?"),
        Tool("clear_done_todos", "Delete the finished (ticked-off) items from the to-do list.",
             params(), clear_done_todos),
    ]
