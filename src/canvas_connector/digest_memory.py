"""The daily digest's memory: one small JSON file in Brad's personal Canvas
files, so a run on his Mac or a later cloud task can both reach it and the
Student data in it never leaves Canvas. Never kept in a Course's Files."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from canvas_connector.client import CanvasClient, CanvasNotFound

MEMORY_FOLDER = "course-desk"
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
    folder_id = _folder_id(client)
    if folder_id is None:
        return Memory()
    file = _find_file(client, folder_id)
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
    folder_id = _folder_id(client)
    if folder_id is None:
        folder_id = int(client.post("/users/self/folders", {"name": MEMORY_FOLDER, "parent_folder_path": "/"})["id"])
    data = json.dumps(_to_json(memory), indent=1).encode()
    client.send_file("/users/self/files", MEMORY_FILE, data, "application/json", folder_id, on_duplicate="overwrite")


def _folder_id(client: CanvasClient) -> int | None:
    try:
        folders = client.get(f"/users/self/folders/by_path/{MEMORY_FOLDER}")
    except CanvasNotFound:
        return None
    return int(folders[-1]["id"]) if folders else None


def _find_file(client: CanvasClient, folder_id: int) -> dict[str, Any] | None:
    files = client.get_all(f"/folders/{folder_id}/files")
    return next((f for f in files if f.get("display_name") == MEMORY_FILE), None)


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
