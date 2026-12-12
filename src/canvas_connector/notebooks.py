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
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from canvas_connector.submissions import QUIZ_ANSWERS_FILE

REPORT_FILE = "notebooks.md"
SUBMISSION_FILE = "submission.md"
SUMMARY_FILE = "submissions.md"
COMMENT_PREFIX = "comment-"
TEST_STUDENT = "Student, Test"

UNRUN_COUNT = 5
ORDER_BREAKS = 3
UNRUN_SHARE = 0.10
MIN_HEADINGS = 3
LABEL_SHARE = 0.5

_HEADING = re.compile(r"^#{1,6}\s*[^\s#]|^\*\*[^*].*\*\*$|^__[^_].*__$")
_NUMBERED_CELL = re.compile(r"^\s*(\d+)[.)](?:\s|$)")
_LABEL = re.compile(r"\bQuestion\s*(\d+)|\bQ\s*(\d+)\b", re.IGNORECASE)
_MISSING_LINE = re.compile(r"^- (?P<name>.+?)(?: \(Canvas user id \d+\))?$")


@dataclass(frozen=True)
class NotebookFacts:
    file: str
    ipynb_name: bool
    readable: bool = True
    code_cells: int = 0
    unrun: int = 0
    order_breaks: int = 0
    errors: tuple[str, ...] = ()
    markdown_cells: int = 0
    headings: tuple[str, ...] = ()
    labels: frozenset[int] = frozenset()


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
    except (ValueError, UnicodeDecodeError, RecursionError, OSError):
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


def _text(cell: dict[str, Any]) -> str:
    source = cell.get("source", "")
    return "".join(source) if isinstance(source, list) else str(source)


def _facts(path: Path, data: dict[str, Any] | None) -> NotebookFacts:
    ipynb = path.name.lower().endswith(".ipynb")
    if data is None:
        return NotebookFacts(file=path.name, ipynb_name=ipynb, readable=False)
    cells = [c for c in data["cells"] if isinstance(c, dict)]
    code = [c for c in cells if c.get("cell_type") == "code"]
    markdown = [c for c in cells if c.get("cell_type") == "markdown"]
    unrun = sum(1 for c in code if _text(c).strip() and c.get("execution_count") is None and not c.get("outputs"))
    breaks, last = 0, None
    for c in code:
        count = c.get("execution_count")
        if isinstance(count, int):
            if last is not None and count <= last:
                breaks += 1
            last = count
    errors = tuple(str(o.get("ename", "Error")) for c in code for o in c.get("outputs") or []
                   if isinstance(o, dict) and o.get("output_type") == "error")
    headings = tuple(line.strip() for c in markdown for line in _text(c).splitlines() if _HEADING.match(line.strip()))
    label_text = [_text(c) for c in markdown] + [
        line for c in code for line in _text(c).splitlines() if line.lstrip().startswith("#")]
    numbered = {int(m.group(1)) for c in markdown if (m := _NUMBERED_CELL.match(_text(c)))}
    labels = frozenset({int(a or b) for text in label_text for a, b in _LABEL.findall(text)} | numbered)
    return NotebookFacts(file=path.name, ipynb_name=ipynb, code_cells=len(code), unrun=unrun, order_breaks=breaks,
                         errors=errors, markdown_cells=len(markdown), headings=headings, labels=labels)


def flags(facts: NotebookFacts, questions: range | None = None) -> list[str]:
    out = [] if facts.ipynb_name else ["not an .ipynb name"]
    if not facts.readable:
        return [*out, "unreadable"]
    if facts.errors:
        out.append(f"{len(facts.errors)} error outputs ({', '.join(dict.fromkeys(facts.errors))})")
    if facts.unrun >= UNRUN_COUNT or (facts.code_cells and facts.unrun / facts.code_cells > UNRUN_SHARE):
        out.append(f"{facts.unrun} code cells never run")
    if facts.order_breaks > ORDER_BREAKS:
        out.append(f"run out of order in {facts.order_breaks} places")
    if len(facts.headings) < MIN_HEADINGS:
        out.append(f"{len(facts.headings)} headings")
    if questions:
        found = len(facts.labels & set(questions))
        if found / len(questions) < LABEL_SHARE:
            out.append(f"labels for {found} of {len(questions)} questions")
    return out


def read_student(folder: Path, questions: range | None = None) -> StudentNotebooks:
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.name not in (SUBMISSION_FILE, QUIZ_ANSWERS_FILE))
    own = [p for p in files if not p.name.startswith(COMMENT_PREFIX)]
    found = []
    for p in own:
        data = _load(p)
        if data is not None or p.name.lower().endswith(".ipynb"):
            try:
                found.append(_facts(p, data))
            except (TypeError, AttributeError, ValueError):
                found.append(_facts(p, None))
    names = {f.file for f in found}
    found_flags = [flag for f in found for flag in flags(f, questions)]
    if not found:
        found_flags.insert(0, "no notebook")
    return StudentNotebooks(
        student=_student_name(folder),
        folder=folder.name,
        notebooks=tuple(found),
        other_files=tuple(p.name for p in own if p.name not in names),
        comment_notebooks=tuple(p.name for p in files if p.name.startswith(COMMENT_PREFIX) and is_notebook(p)),
        flags=tuple(found_flags),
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


def report(students: list[StudentNotebooks], missing: list[str], assignment: str, course: str,
           questions: range | None = None) -> str:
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
        "| Student | File | Code cells | Never run | Order breaks | Errors | Headings | Labels | Flags |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    flagged: list[tuple[StudentNotebooks, NotebookFacts]] = []
    for s in with_notebook:
        for nb in s.notebooks:
            found = flags(nb, questions)
            if found:
                flagged.append((s, nb))
            out.append(
                f"| {_cell(s.student)} | {_cell(nb.file)} | {nb.code_cells} | {nb.unrun} | {nb.order_breaks} | "
                f"{len(nb.errors)} | {len(nb.headings)} | {len(nb.labels)} | {_cell('; '.join(found) or 'none')} |"
            )
    if flagged:
        out += ["", "## Outlines of flagged notebooks"]
        for s, nb in flagged:
            out += ["", f"### {s.student}: {nb.file}", ""]
            out += [f"    {h}" for h in nb.headings] or ["No headings."]
    return "\n".join(out) + "\n"


def _comment_note(s: StudentNotebooks) -> str:
    return f" (notebook attached to a comment: {', '.join(s.comment_notebooks)})" if s.comment_notebooks else ""


def as_json(students: list[StudentNotebooks], missing: list[str], assignment: str, course: str) -> dict[str, Any]:
    return {
        "assignment": assignment,
        "course": course,
        "did_not_submit": missing,
        "students": [
            {
                "student": s.student,
                "folder": s.folder,
                "flags": list(s.flags),
                "other_files": list(s.other_files),
                "comment_notebooks": list(s.comment_notebooks),
                "notebooks": [
                    {**asdict(nb), "errors": list(nb.errors), "headings": list(nb.headings), "labels": sorted(nb.labels)}
                    for nb in s.notebooks
                ],
            }
            for s in students
        ],
    }

