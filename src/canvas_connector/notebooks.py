"""The Notebook check: every student's uploaded notebook read from the folders
``canvas download`` saved, never run, with who uploaded none and the
mechanical facts about each notebook. What the facts mean for a deduction is
Brad's decision; this module only reports them.

A file is a notebook when its contents parse as JSON with a ``cells`` list and
an ``nbformat`` key, whatever its name: students upload notebooks without the
``.ipynb`` extension, and a quiz upload's ``question-N-`` prefix is the
question's position, not its label.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from canvas_connector.submissions import QUIZ_ANSWERS_FILE

REPORT_FILE = "notebooks.md"
SUBMISSION_FILE = "submission.md"
SUMMARY_FILE = "submissions.md"
COMMENT_PREFIX = "comment-"
TEST_STUDENT = "Student, Test"

_MISSING_LINE = re.compile(r"^- (?P<name>.+?)(?: \(Canvas user id \d+\))?$")


@dataclass(frozen=True)
class NotebookFacts:
    file: str
    ipynb_name: bool


@dataclass(frozen=True)
class StudentNotebooks:
    student: str
    folder: str
    notebooks: tuple[NotebookFacts, ...]
    other_files: tuple[str, ...]
    comment_notebooks: tuple[str, ...]
    flags: tuple[str, ...]


def _load(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_bytes())
    except (ValueError, UnicodeDecodeError):
        return None
    if isinstance(data, dict) and isinstance(data.get("cells"), list) and "nbformat" in data:
        return data
    return None


def is_notebook(path: Path) -> bool:
    return _load(path) is not None


def _student_name(folder: Path) -> str:
    path = folder / SUBMISSION_FILE
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("# "):
                return line[2:].strip()
    return folder.name


def _facts(path: Path) -> NotebookFacts:
    return NotebookFacts(file=path.name, ipynb_name=path.name.lower().endswith(".ipynb"))


def _flags(facts: NotebookFacts) -> list[str]:
    return [] if facts.ipynb_name else ["not an .ipynb name"]


def read_student(folder: Path, questions: range | None = None) -> StudentNotebooks:
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.name not in (SUBMISSION_FILE, QUIZ_ANSWERS_FILE))
    own = [p for p in files if not p.name.startswith(COMMENT_PREFIX)]
    found = [_facts(p) for p in own if is_notebook(p)]
    names = {f.file for f in found}
    flags = [flag for f in found for flag in _flags(f)]
    if not found:
        flags.insert(0, "no notebook")
    return StudentNotebooks(
        student=_student_name(folder),
        folder=folder.name,
        notebooks=tuple(found),
        other_files=tuple(p.name for p in own if p.name not in names),
        comment_notebooks=tuple(p.name for p in files if p.name.startswith(COMMENT_PREFIX) and is_notebook(p)),
        flags=tuple(flags),
    )


def missing_students(summary: Path) -> list[str]:
    if not summary.is_file():
        return []
    lines = summary.read_text(encoding="utf-8").split("## Missing", 1)
    if len(lines) < 2:
        return []
    names: list[str] = []
    for line in lines[1].split("\n## ", 1)[0].splitlines():
        m = _MISSING_LINE.match(line.strip())
        if m and m.group("name") != TEST_STUDENT:
            names.append(m.group("name"))
    return names


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def report(students: list[StudentNotebooks], missing: list[str], assignment: str, course: str) -> str:
    with_notebook = [s for s in students if s.notebooks]
    no_upload = [s for s in students if not s.notebooks and not s.other_files]
    not_notebook = [s for s in students if not s.notebooks and s.other_files]
    out = [
        f"# Notebook check: {assignment} in {course}",
        "",
        f"{len(students)} submissions: {len(with_notebook)} with a notebook, "
        f"{len(no_upload) + len(not_notebook)} with no notebook file, {len(missing)} did not submit. "
        "Notebooks were read, never run.",
        "",
        "## Did not submit",
        "",
        *([f"- {name}" for name in missing] or ["None."]),
        "",
        "## No file uploaded",
        "",
        *([f"- {s.student}" + _comment_note(s) for s in no_upload] or ["None."]),
        "",
        "## Not a notebook file",
        "",
        *([f"- {s.student}: {', '.join(s.other_files)}" + _comment_note(s) for s in not_notebook] or ["None."]),
        "",
        "## Notebooks",
        "",
        "| Student | File | Flags |",
        "| --- | --- | --- |",
    ]
    for s in with_notebook:
        for nb in s.notebooks:
            flags = _flags(nb)
            out.append(f"| {_cell(s.student)} | {_cell(nb.file)} | {_cell('; '.join(flags) or 'none')} |")
    return "\n".join(out) + "\n"


def _comment_note(s: StudentNotebooks) -> str:
    return f" (notebook attached to a comment: {', '.join(s.comment_notebooks)})" if s.comment_notebooks else ""
