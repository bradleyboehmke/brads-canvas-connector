"""The Course Desk folder: where the Digest and Week ahead keep their reports,
triage files and the Digest's Memory file. It is `course-desk/` in Brad's
personal Canvas files, which only he can open and which a run anywhere with
his token can reach (ADR 0005). A copy of each report also goes under
CANVAS_DATA_DIR when that folder is set, for reading in an editor."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from canvas_connector.client import CanvasClient, CanvasNotFound
from canvas_connector.submissions import DATA_DIR_VAR, student_data_folder

DESK_FOLDER = "course-desk"
KINDS = ("digest", "week", "upload-check")


@dataclass(frozen=True)
class SavedReport:
    canvas_path: str  # e.g. "course-desk/week/2027-01-11.md", in Brad's Canvas files
    local: Path | None  # the copy under CANVAS_DATA_DIR, when that folder is set


def report_fields(saved: SavedReport | None, partial: bool) -> dict[str, Any]:
    """The JSON fields every Course Desk report carries: where it was saved and
    whether the run was partial."""
    return {
        "report": saved.canvas_path if saved else None,
        "local": str(saved.local) if saved and saved.local else None,
        "partial": partial,
    }


def report_file(stem: str, partial: bool) -> str:
    """A report's file name: ``2027-01-13.md``, or ``2027-01-13-partial.md``
    for a run narrowed by --since, --course, --quiz, --week or --term."""
    return f"{stem}-partial.md" if partial else f"{stem}.md"


def folder_id(client: CanvasClient, path: str) -> int | None:
    """The id of a folder in Brad's files, by path ("course-desk/week"), or None."""
    try:
        folders = client.get(f"/users/self/folders/by_path/{path}")
    except CanvasNotFound:
        return None
    return int(folders[-1]["id"]) if folders else None


def ensure_folder(client: CanvasClient, path: str) -> int:
    """A folder in Brad's files, made (with any missing parents) if it isn't there."""
    found = folder_id(client, path)
    if found is not None:
        return found
    parent, _, name = path.rpartition("/")
    made = client.post("/users/self/folders", {"name": name, "parent_folder_path": parent or "/"})
    return int(made["id"])


def find_file(client: CanvasClient, folder: int, name: str) -> dict[str, Any] | None:
    files = client.get_all(f"/folders/{folder}/files")
    return next((f for f in files if f.get("display_name") == name), None)


def upload(client: CanvasClient, path: str, name: str, data: bytes, content_type: str) -> None:
    """Save a file into a folder of Brad's files, replacing one with the same name."""
    client.send_file("/users/self/files", name, data, content_type, ensure_folder(client, path), on_duplicate="overwrite")


def local_folder(environ: Mapping[str, str], kind: str) -> Path | None:
    """CANVAS_DATA_DIR/<kind>, or None when CANVAS_DATA_DIR isn't set."""
    if not environ.get(DATA_DIR_VAR, "").strip():
        return None
    return student_data_folder(environ) / kind


def save_report(client: CanvasClient, environ: Mapping[str, str], kind: str, name: str, text: str) -> SavedReport:
    """Save a report or triage file as course-desk/<kind>/<name> in Brad's
    Canvas files, plus the local copy when CANVAS_DATA_DIR is set."""
    if kind not in KINDS:
        raise ValueError(f"'{kind}' is not a kind of report. Use one of: {', '.join(KINDS)}.")
    path = f"{DESK_FOLDER}/{kind}"
    upload(client, path, name, text.encode(), "text/markdown")
    local = local_folder(environ, kind)
    if local is not None:
        local.mkdir(parents=True, exist_ok=True)
        local = local / name
        local.write_text(text)
    return SavedReport(f"{path}/{name}", local)
