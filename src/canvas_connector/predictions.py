"""A Predictions question: a quiz file-upload question where each student
uploads a CSV of predicted probabilities for a hidden test set. It is scored
by the ROC AUC of those predictions against hidden labels, and the AUCs are
then curved within each Course into points.

``canvas predictions`` finds each student's file, reads it, computes the AUC
and records the result in the question's section of the student's quiz
Feedback file. ``canvas curve`` turns the recorded results into scores and
writes them into the section headings, where ``canvas upload`` reads them as
it reads any other Hand-graded question.
"""

from __future__ import annotations

import csv
import io
import math
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from canvas_connector.grading import POINTS_HEADING
from canvas_connector.quiz_grading import (
    COMMENT_HEADING,
    FUDGE_HEADING,
    NOTES_HEADING,
    USE_EXISTING,
    QuestionNow,
    QuizQuestion,
)


def roc_auc(labels: Sequence[int], scores: Sequence[float]) -> float:
    """The ROC AUC as the Mann-Whitney statistic: the chance a random positive
    is ranked above a random negative, a tie counting half."""
    positives = sum(1 for label in labels if label == 1)
    negatives = len(labels) - positives
    if positives == 0 or negatives == 0:
        raise ValueError("The labels need both classes to compute a ROC AUC.")
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and scores[order[end + 1]] == scores[order[start]]:
            end += 1
        mean_rank = (start + end) / 2 + 1  # ties share the mean of their 1-based ranks
        for k in range(start, end + 1):
            ranks[order[k]] = mean_rank
        start = end + 1
    positive_ranks = sum(rank for rank, label in zip(ranks, labels) if label == 1)
    return (positive_ranks - positives * (positives + 1) / 2) / (positives * negatives)


# --- results and the curve ------------------------------------------------------

PENALTY_POINTS = 2  # the Format penalty: once per file, however many problems it had

VALID = "valid"
RECOVERED = "recovered"
NEEDS_RECOVERY = "needs recovery"
UNRECOVERABLE = "unrecoverable"
MISSING = "missing"
STATUSES = (VALID, RECOVERED, NEEDS_RECOVERY, UNRECOVERABLE, MISSING)


@dataclass(frozen=True)
class Result:
    """One student's predictions: their status, ROC AUC (None with no usable
    file), Format penalty (0 or 2 points) and anything worth noting."""

    status: str
    auc: float | None
    penalty: int
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class CurveSettings:
    """The published formula's numbers: score = base + spread x (AUC - average)
    / (best - average), kept within floor and top, less the Format penalty,
    and never below floor for anyone with an AUC. With a cutoff, an AUC at or
    above it scores at least base before the Format penalty comes off. With
    the penalty waived, a Format penalty is still recorded but costs nothing."""

    base: float = 25
    spread: float = 5
    floor: float = 15
    top: float = 30
    unrecoverable: float = 15
    penalty_points: float = PENALTY_POINTS
    cutoff: float | None = None
    waive_penalty: bool = False


@dataclass(frozen=True)
class Curve:
    scores: dict[str, float]
    average: float
    best: float


def curve(
    results: Mapping[str, Result],
    settings: CurveSettings = CurveSettings(),
    frozen: tuple[float, float] | None = None,
) -> Curve:
    """Each student's points, by key, from the Course's AUCs. The average and
    best come from every student with an AUC, or from ``frozen`` (average,
    best), so a late file is scored against the curve everyone else got."""
    aucs = [r.auc for r in results.values() if r.auc is not None]
    if frozen is not None:
        average, best = frozen
        if best < average:
            raise ValueError(f"The best AUC ({best:g}) can't be below the average ({average:g}).")
    elif aucs:
        average, best = sum(aucs) / len(aucs), max(aucs)
    else:
        average = best = 0.0
    scores: dict[str, float] = {}
    for key, result in results.items():
        if result.auc is None:
            scores[key] = settings.unrecoverable if result.status == UNRECOVERABLE else 0.0
            continue
        if best > average:
            points = settings.base + settings.spread * (result.auc - average) / (best - average)
        else:
            points = settings.base
        points = min(settings.top, max(settings.floor, points))
        if settings.cutoff is not None and result.auc >= settings.cutoff:
            points = max(settings.base, points)
        if result.penalty and not settings.waive_penalty:
            points = max(settings.floor, points - settings.penalty_points)
        scores[key] = round(points, 4)
    return Curve(scores, average, best)


# --- labels and predictions files -------------------------------------------------



def read_labels(path: Path, column: str = "Status", positive: str = "Left") -> list[int]:
    """The hidden labels, in test-set order: 1 for the positive class, 0 otherwise."""
    rows = _rows(path)
    if rows is None or not rows:
        raise ValueError(f"The labels file {path} is not a readable CSV file.")
    header = [cell.strip() for cell in rows[0]]
    if column not in header:
        raise ValueError(f"The labels file {path} has no '{column}' column (it has {', '.join(header)}).")
    at = header.index(column)
    labels = [1 if len(row) > at and row[at].strip() == positive else 0 for row in rows[1:]]
    if len(set(labels)) < 2:
        raise ValueError(f"The labels file {path} needs both '{positive}' and another value in '{column}'.")
    return labels


@dataclass(frozen=True)
class ReadPredictions:
    """A predictions file read: its values in ID order and whether a Format
    penalty applies, or (values None) the problems that mean it needs Recovery."""

    values: list[float] | None
    penalty: bool = False
    problems: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


def _rows(path: Path) -> list[list[str]] | None:
    """A CSV's non-blank rows, or None for a file that isn't text: Excel's
    "CSV UTF-8" byte-order mark and any line endings read as normal."""
    data = path.read_bytes()
    if any(byte < 32 and byte not in (9, 10, 13) for byte in data):
        return None
    try:
        text = data.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except (UnicodeDecodeError, csv.Error):
        return None
    return [row for row in rows if any(cell.strip() for cell in row)]


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def read_predictions(path: Path, rows: int) -> ReadPredictions:
    """A predictions file checked against the number of test customers. The
    expected layout is ``id,prediction`` (any case) with IDs 1 to ``rows``;
    a file whose contents had to be fixed to read costs the Format penalty."""
    found = _rows(path)
    if found is None:
        return ReadPredictions(None, problems=("not a readable CSV file",))
    if not found:
        return ReadPredictions(None, problems=("the file is empty",))
    penalty = False
    notes: list[str] = []
    header = [cell.strip() for cell in found[0]]
    body = found[1:]
    if all(_number(cell) is not None for cell in header):
        header, body = [""] * len(header), found
        penalty = True
        notes.append("no header row")
    if len(header) > 1 and header[0].lower() in ("", "index", "unnamed: 0"):
        header, body = header[1:], [row[1:] for row in body]
        penalty = True
        notes.append("leftover index column")
    names = [h.lower() for h in header]
    if len(header) == 2 and set(names) == {"id", "prediction"}:
        id_at, value_at = names.index("id"), names.index("prediction")
    elif len(header) == 2:
        id_at, value_at = 0, 1
        penalty = True
        if any(header):
            notes.append(f"columns named {header[0] or '(blank)'} and {header[1] or '(blank)'}")
    elif len(header) == 1:
        id_at, value_at = None, 0
        penalty = True
        notes.append("no ID column")
    else:
        shown = ", ".join(h or "(blank)" for h in header)
        return ReadPredictions(None, problems=(f"expected id and prediction columns; found {len(header)} columns: {shown}",))
    if len(body) != rows:
        return ReadPredictions(None, problems=(f"has {len(body)} rows of predictions; the test set has {rows}",))
    problems: list[str] = []
    values: list[float] = []
    for row in body:
        cell = row[value_at].strip() if len(row) > value_at else ""
        value = _number(cell) if cell.lower() not in ("", "nan", "na") else None
        if value is None:
            problems.append("missing predictions" if cell.lower() in ("", "nan", "na") else f"a prediction that is not a number ('{cell}')")
        elif not 0 <= value <= 1:
            problems.append(f"a prediction not between 0 and 1 ({cell})")
        values.append(value if value is not None else math.nan)
    if problems:
        return ReadPredictions(None, problems=tuple(dict.fromkeys(problems)))
    if id_at is not None:
        ids: list[int] = []
        for row in body:
            number = _number(row[id_at].strip()) if len(row) > id_at else None
            if number is None or number != int(number):
                return ReadPredictions(None, problems=(f"an ID that is not a whole number ('{row[id_at] if len(row) > id_at else ''}')",))
            ids.append(int(number))
        if sorted(ids) == list(range(rows)):
            ids = [i + 1 for i in ids]
            penalty = True
            notes.append("IDs counted from 0")
        if sorted(ids) != list(range(1, rows + 1)):
            return ReadPredictions(None, problems=(f"IDs are not 1 to {rows}, each once",))
        by_id = dict(zip(ids, values))
        values = [by_id[i] for i in range(1, rows + 1)]
    if all(v in (0, 1) for v in values):
        notes.append("hard labels, not probabilities")
    return ReadPredictions(values, penalty, (), tuple(notes))


def is_ignored_or_outside_repo(path: Path) -> bool:
    """Whether a file is safe from being committed: outside every git working
    tree, or ignored by the one it sits in."""
    path = path.resolve()
    for parent in path.parents:
        if (parent / ".git").exists():
            done = subprocess.run(["git", "-C", str(parent), "check-ignore", "-q", str(path)], capture_output=True)
            return done.returncode == 0
    return True


# --- which file counts for each student -----------------------------------------

COMMENT_PREFIX = "comment-"


def recovered_folder(assignment_folder: Path, question: int) -> Path:
    """Where the skill writes recovered predictions, one ``<student folder>.csv``
    each: outside the student's own folder, which a fresh download replaces."""
    return assignment_folder / "grading-work" / f"q{question}-recovered"


def score_student(submission: Path | None, recovered: Path | None, labels: list[int], question: int) -> Result:
    """One student's predictions, from the first of: a valid CSV uploaded to
    the question; a CSV attached to a submission comment (Format penalty); a
    recovered file (Format penalty). Two CSVs at one step need Recovery, so
    Brad picks which counts: the command never moves on to a later step."""
    files = sorted(p for p in submission.iterdir() if p.is_file()) if submission and submission.is_dir() else []
    uploads = [p for p in files if p.name.startswith(f"question-{question}-")]
    comments = [p for p in files if p.name.startswith(COMMENT_PREFIX) and _is_csv(p)]
    upload_csvs = [p for p in uploads if _is_csv(p)]
    problems: list[str] = []
    if len(upload_csvs) == 1:
        read = read_predictions(upload_csvs[0], len(labels))
        if read.values is not None:
            notes = list(read.notes)
            if comments:
                notes.append(f"ignored {', '.join(p.name for p in comments)}: the quiz upload was already a valid CSV")
            return _scored(VALID, read, labels, notes, read.penalty)
        problems += [f"{upload_csvs[0].name}: {p}" for p in read.problems]
    elif len(upload_csvs) > 1:
        problems.append(f"more than one CSV uploaded: {', '.join(p.name for p in upload_csvs)}")
    else:
        problems += [f"uploaded {p.name} ({p.suffix or 'no extension'}), not a CSV" for p in uploads]
    # With two uploaded CSVs Brad picks one, and the skill records his pick as
    # a recovered file, so a comment CSV can't decide it.
    if len(upload_csvs) <= 1 and len(comments) == 1:
        read = read_predictions(comments[0], len(labels))
        if read.values is not None:
            return _scored(VALID, read, labels, [f"sent as a comment attachment ({comments[0].name})", *read.notes], True)
        problems += [f"{comments[0].name}: {p}" for p in read.problems]
    elif len(comments) > 1:
        problems.append(f"more than one CSV sent by comment: {', '.join(p.name for p in comments)}")
    if recovered is not None and recovered.is_file():
        read = read_predictions(recovered, len(labels))
        if read.values is not None:
            return _scored(RECOVERED, read, labels, list(read.notes), True)
        problems += [f"recovered file: {p}" for p in read.problems]
    if not uploads and not comments and not problems:
        return Result(MISSING, None, 0)
    return Result(NEEDS_RECOVERY, None, 0, tuple(problems))


# A .csv extension, then at most a copy or part marker a browser or Canvas
# added after it: "predictions.csv (1)", "predictions.csv (part 3)".
_CSV_NAME = re.compile(r"\.csv(\s*\([^()]*\))?\s*$", re.IGNORECASE)


def _is_csv(path: Path) -> bool:
    return _CSV_NAME.search(path.name) is not None


def _scored(status: str, read: ReadPredictions, labels: list[int], notes: list[str], penalty: bool) -> Result:
    assert read.values is not None
    auc = roc_auc(labels, read.values)
    if auc < 0.5:
        notes.append("below 0.5: probabilities may be for the wrong class")
    return Result(status, auc, PENALTY_POINTS if penalty else 0, tuple(notes))


# --- the question's section of a quiz Feedback file -----------------------------

AUC_LINE = "ROC AUC"
STATUS_LINE = "Status"
PENALTY_LINE = "Format penalty"
NOTES_LINE = "Notes"
_RESULT_LINE = re.compile(rf"^({AUC_LINE}|{STATUS_LINE}|{PENALTY_LINE}|{NOTES_LINE}):(.*)$")


def _section_bounds(lines: list[str], question: int) -> tuple[int, int] | None:
    """The question's section as line indexes [start, end): its heading up to
    the next ``## `` heading or the end of the file."""
    heading = re.compile(rf"^## Question\s+{question}\b")
    for start, line in enumerate(lines):
        if heading.match(line):
            end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
            return start, end
    return None


def _result_lines(result: Result) -> list[str]:
    lines = [
        f"{AUC_LINE}: {result.auc:.4f}" if result.auc is not None else f"{AUC_LINE}:",
        f"{STATUS_LINE}: {result.status}",
        f"{PENALTY_LINE}: {result.penalty}",
    ]
    if result.notes:
        lines.append(f"{NOTES_LINE}: {'; '.join(result.notes)}")
    return [line + "\n" for line in lines]


def write_result(path: Path, question: QuizQuestion, result: Result, existing: QuestionNow | None) -> Result:
    """Record one student's result in the question's section of their Feedback
    file, adding the section after the other questions and before any Fudge
    points if it isn't there. Only the result lines change: the heading's
    score, the comment and the notes stay, and so does a ``Status:
    unrecoverable`` line while no file can be read. Returns what was written."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    bounds = _section_bounds(lines, question.number)
    if bounds is None:
        block = [f"## Question {question.number}: {question.name} (/{question.points:g})\n", "\n", *_result_lines(result)]
        if existing is not None and existing.scored:
            block += ["\n", f"Existing score: {existing.points:g}\n", f"Use: {USE_EXISTING}\n"]
        block += ["\n", f"### {COMMENT_HEADING}\n", "\n", f"### {NOTES_HEADING}\n"]
        fudge = next((i for i, line in enumerate(lines) if line.startswith("## ") and FUDGE_HEADING.match(line[3:].strip())), None)
        if fudge is not None:
            lines[fudge:fudge] = [*block, "\n"]
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines += ["\n", *block]
    else:
        start, end = bounds
        section = lines[start:end]
        lead_end = next((i for i, line in enumerate(section) if line.startswith("### ")), len(section))
        old = [i for i in range(1, lead_end) if _RESULT_LINE.match(section[i].rstrip("\n"))]
        if result.status == NEEDS_RECOVERY and any(
            section[i].strip().lower() == f"{STATUS_LINE.lower()}: {UNRECOVERABLE}" for i in old
        ):
            result = Result(UNRECOVERABLE, None, 0, result.notes)
        new = _result_lines(result)
        if old:
            at = old[0]
            section = [line for i, line in enumerate(section) if i not in old]
            section[at:at] = new
        else:
            blank_follows = len(section) > 1 and section[1].strip() == ""
            section[1:1] = ["\n", *new] if blank_follows else ["\n", *new, "\n"]
        lines[start:end] = section
    path.write_text("".join(lines), encoding="utf-8")
    return result


def read_result(path: Path, question: int) -> Result | None:
    """The result recorded in the question's section, or None with no section.
    The AUC is the 4-decimal figure written; the curve recomputes it."""
    lines = path.read_text(encoding="utf-8").splitlines()
    bounds = _section_bounds(lines, question)
    if bounds is None:
        return None
    found: dict[str, str] = {}
    for line in lines[bounds[0] + 1 : bounds[1]]:
        if line.startswith("### "):
            break
        if match := _RESULT_LINE.match(line):
            found[match[1]] = match[2].strip()
    auc = _number(found.get(AUC_LINE, ""))
    penalty = _number(found.get(PENALTY_LINE, "0") or "0")
    notes = tuple(n.strip() for n in found.get(NOTES_LINE, "").split(";") if n.strip())
    return Result(found.get(STATUS_LINE, "").lower(), auc, int(penalty or 0), notes)


def write_score(path: Path, question: int, score: float) -> None:
    """Write the question's score into its section heading, to 4 decimals."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    bounds = _section_bounds(lines, question)
    if bounds is None:
        raise LookupError(f"{path.name} has no section for Question {question}")
    heading = lines[bounds[0]]
    points = POINTS_HEADING.match(heading[3:].strip())
    if points is None:
        raise ValueError(f"{path.name}: Question {question} has no (score/points) at the end of its heading")
    written = f"{round(score, 4):.4f}".rstrip("0").rstrip(".")
    lines[bounds[0]] = f"## {points['name']} ({written}/{points['possible']})\n"
    path.write_text("".join(lines), encoding="utf-8")


# --- the report ----------------------------------------------------------------

REPORT_FILE = "q{question}-predictions.md"


@dataclass(frozen=True)
class StudentResult:
    name: str
    folder: str
    result: Result


def status_counts(results: Sequence[Result]) -> dict[str, int]:
    return {status: sum(1 for r in results if r.status == status) for status in STATUSES}


def counts_line(results: Sequence[Result]) -> str:
    counts = status_counts(results)
    needs = "needs recovery" if counts[NEEDS_RECOVERY] == 1 else "need recovery"
    return (
        f"{counts[VALID]} valid, {counts[RECOVERED]} recovered, {counts[NEEDS_RECOVERY]} {needs}, "
        f"{counts[UNRECOVERABLE]} unrecoverable, {counts[MISSING]} missing"
    )


def report(students: Sequence[StudentResult], assignment: str, course: str, question: QuizQuestion) -> str:
    """Every student's status, AUC, Format penalty and notes, with those who
    need Recovery listed first."""
    title = f"# Question {question.number} predictions: {assignment}, {course}"
    lines = [title, "", f"{plural_submissions(len(students))}: {counts_line([s.result for s in students])}.", ""]
    lines += ["## Needs recovery", ""]
    needs = [s for s in students if s.result.status == NEEDS_RECOVERY]
    lines += [f"- {s.name} ({s.folder}): {'; '.join(s.result.notes)}" for s in needs] or ["None."]
    lines += ["", "## Everyone", "", "| Student | Status | ROC AUC | Format penalty | Notes |", "|---|---|---|---|---|"]
    for s in sorted(students, key=lambda s: (s.result.status != NEEDS_RECOVERY, s.name)):
        auc = f"{s.result.auc:.4f}" if s.result.auc is not None else "-"
        notes = "; ".join(s.result.notes).replace("|", "\\|")
        lines.append(f"| {s.name} | {s.result.status} | {auc} | {s.result.penalty} | {notes} |")
    return "\n".join(lines) + "\n"


def plural_submissions(count: int) -> str:
    return f"{count} submission" if count == 1 else f"{count} submissions"


def still_matches(recorded: Result, rescored: Result) -> bool:
    """Whether what ``canvas predictions`` recorded still matches the files:
    the same status and penalty, and the same AUC to the 4 decimals written."""
    if (recorded.status, recorded.penalty) != (rescored.status, rescored.penalty):
        return False
    if recorded.auc is None or rescored.auc is None:
        return recorded.auc is rescored.auc
    return f"{recorded.auc:.4f}" == f"{rescored.auc:.4f}"


# --- the Grading summary's curve section -----------------------------------------

SUMMARY_FILE = "grading-summary.md"


def curve_section(
    question: QuizQuestion, results: Mapping[str, Result], found: Curve, settings: CurveSettings, frozen: bool,
    pooled: int | None = None, courses: Sequence[str] = (),
) -> str:
    """The curve as one Course's Grading summary records it: the average and
    best (and how to freeze them), then that Course's score distribution and
    counts by status. ``pooled`` students with an AUC set the average, across
    ``courses`` when the Offering was curved together. No names."""
    s = settings
    if pooled is None:
        pooled = sum(1 for r in results.values() if r.auc is not None)
    across = f" across {', '.join(courses)}" if courses else ""
    source = "frozen" if frozen else f"from {pooled} students with an AUC{across}"
    cutoff = (f"; an AUC of at least {s.cutoff:g} scores at least {s.base:g} before the Format penalty"
              if s.cutoff is not None else "")
    keep = f" --cutoff {s.cutoff!r}" if s.cutoff is not None else ""
    penalty = ("Format penalty waived" if s.waive_penalty
               else f"less {s.penalty_points:g} for a Format penalty")
    if s.waive_penalty:
        keep += " --no-penalty"
        cutoff = cutoff.replace(" before the Format penalty", "")
    lines = [
        f"# Question {question.number} (curved)",
        "",
        f"- Average AUC: {found.average:.4f} ({source})",
        f"- Best AUC: {found.best:.4f}",
        f"- Formula: min({s.top:g}, max({s.floor:g}, {s.base:g} + {s.spread:g} x (AUC - average) / (best - average))), "
        f"{penalty}, never below {s.floor:g}{cutoff}; "
        f"unrecoverable {s.unrecoverable:g}; missing 0.",
        f"- To freeze this curve for a late file: `--average {found.average!r} --best {found.best!r}{keep}`",
        "",
        "## Score distribution",
        "",
        "| Score | Students |",
        "|---|---|",
    ]
    bands: dict[int, int] = {}
    for score in (found.scores[k] for k in results):
        bands[math.floor(score)] = bands.get(math.floor(score), 0) + 1
    for band in sorted(bands, reverse=True):
        label = f"{band}" if band >= s.top or band == 0 else f"{band} to under {band + 1}"
        lines.append(f"| {label} | {bands[band]} |")
    counts = status_counts(list(results.values()))
    penalized = sum(1 for r in results.values() if r.penalty)
    lines += ["", "## Counts by status", ""]
    lines += [f"- {status}: {counts[status]}" for status in STATUSES if status != NEEDS_RECOVERY]
    lines += [f"- Format penalty: {penalized}"]
    return "\n".join(lines) + "\n"


def replace_summary_section(path: Path, question: int, section: str) -> None:
    """Write the curve section into the Grading summary, replacing an earlier
    one (up to the next ``# `` heading) and leaving the rest as it was."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    lines = text.splitlines(keepends=True)
    heading = f"# Question {question} (curved)"
    start = next((i for i, line in enumerate(lines) if line.rstrip("\n") == heading), None)
    if start is None:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines += (["\n"] if lines else []) + [section]
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("# ")), len(lines))
        lines[start:end] = [section + ("\n" if end < len(lines) else "")]
    path.write_text("".join(lines), encoding="utf-8")
