"""The daily digest's memory: one small JSON file in Brad's personal Canvas
files, so a run on his Mac or a later cloud task can both reach it and the
Student data in it never leaves Canvas. Never kept in a Course's Files."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from canvas_connector.client import CanvasClient
from canvas_connector.course_desk import DESK_FOLDER, find_file, folder_id, upload

MEMORY_FOLDER = DESK_FOLDER
MEMORY_FILE = "digest-state.json"
MEMORY_PATH = f"{MEMORY_FOLDER}/{MEMORY_FILE}"


class DamagedMemory(ValueError):
    """The memory file exists but can't be read."""


@dataclass
class CourseMemory:
    name: str  # the Course's qualified name, for a person reading the file
    # Students as [{"id", "name"}]; None until a full run has recorded the Course.
    baseline: list[dict[str, Any]] | None = None  # at the start of today's window
    latest: list[dict[str, Any]] | None = None  # at the last full run
    cleared: list[int] = field(default_factory=list)  # Open Forum entry ids Brad cleared


@dataclass
class Memory:
    last_full_run: datetime | None = None
    window_start: datetime | None = None  # where today's full runs start
    courses: dict[int, CourseMemory] = field(default_factory=dict)


def load_memory(client: CanvasClient) -> Memory:
    """The memory, or an empty one if the folder or file isn't there yet."""
    folder = folder_id(client, MEMORY_FOLDER)
    if folder is None:
        return Memory()
    file = find_file(client, folder, MEMORY_FILE)
    if file is None:
        return Memory()
    raw = client.download(str(file["url"]))
    try:
        return _from_json(json.loads(raw))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise DamagedMemory(
            f"The digest's memory file ({MEMORY_PATH} in your Canvas files) can't be read: {exc}. "
            "Fix or delete it in Canvas; the digest won't overwrite it."
        ) from exc


def save_memory(client: CanvasClient, memory: Memory) -> None:
    upload(client, MEMORY_FOLDER, MEMORY_FILE, json.dumps(_to_json(memory), indent=1).encode(), "application/json")


def _time(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _to_json(memory: Memory) -> dict[str, Any]:
    return {
        "version": 1,
        "last_full_run": _iso(memory.last_full_run),
        "window_start": _iso(memory.window_start),
        "courses": {
            str(cid): {"name": c.name, "baseline": c.baseline, "latest": c.latest, "cleared": c.cleared}
            for cid, c in memory.courses.items()
        },
    }


def _from_json(raw: Any) -> Memory:
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ValueError("not a version 1 digest memory")
    return Memory(
        last_full_run=_time(raw.get("last_full_run")),
        window_start=_time(raw.get("window_start")),
        courses={
            int(cid): CourseMemory(
                str(c["name"]),
                _students(c.get("baseline")),
                _students(c.get("latest")),
                [int(i) for i in c.get("cleared") or []],
            )
            for cid, c in (raw.get("courses") or {}).items()
        },
    )


def _students(raw: Any) -> list[dict[str, Any]] | None:
    return None if raw is None else [dict(s) for s in raw]
