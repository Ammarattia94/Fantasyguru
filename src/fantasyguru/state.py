"""What has been posted (so nothing is posted twice) and the snapshots that need yesterday's data."""
from __future__ import annotations

import json
from pathlib import Path

from .config import STATE_PATH

EMPTY = {"done": {}, "prices": {}, "injuries_seen": ""}


def load(path: Path = STATE_PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        data = {}
    return {**EMPTY, **data}


def save(state: dict, path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def apply(state: dict, update: dict) -> dict:
    """Merge a post's state update: done keys are added, other fields replaced."""
    for k, v in update.items():
        if k == "done":
            state["done"].update(v)
        else:
            state[k] = v
    # keep the done list short: daily keys older than ~60 entries are not needed
    if len(state["done"]) > 400:
        state["done"] = dict(sorted(state["done"].items(), key=lambda kv: kv[1])[-300:])
    return state
