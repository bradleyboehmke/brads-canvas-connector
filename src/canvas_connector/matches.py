"""The Matching answers check: every student's answer to each essay question
of a quiz compared with every other student's answer to that question, across
an Offering, read from the ``quiz-answers.md`` files ``canvas download`` saved.

Each answer is broken into overlapping runs of words (shingles). A pair's
overlap is the share of the shorter answer's shingles that the other answer
also has, so a copy pasted into a longer answer still scores high, while two
answers that only report the same results in their own words share few runs.
Pairs over the threshold are listed for Claude and Brad to read; what a match
means is Brad's decision.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from canvas_connector.quiz_answers import COMMENT
from canvas_connector.submissions import QUIZ_ANSWERS_FILE

SHINGLE_WORDS = 6
DEFAULT_THRESHOLD = 0.5
REPORT_FILE = "matches.md"

_HEADING = re.compile(r"^## Question (?P<number>\d+): (?P<name>.*)$")
_WORD = re.compile(r"[a-z0-9]+(?:['.][a-z0-9]+)*")


@dataclass(frozen=True)
class Answer:
    student: str  # with their Course, e.g. "Quinn, Avery (bana4080-002)"
    number: int
    question: str
    text: str


@dataclass(frozen=True)
class Pair:
    first: str
    second: str
    overlap: float


@dataclass(frozen=True)
class MatchGroup:
    number: int
    question: str
    students: list[str]
    pairs: list[Pair]


def read_answers(submissions: Path, assignment_name: str, course_label: str) -> list[Answer]:
    """The essay answers in every ``quiz-answers.md`` under a downloaded assignment's ``submissions/`` folder."""
    answers: list[Answer] = []
    for path in sorted(submissions.glob(f"*/{QUIZ_ANSWERS_FILE}")):
        lines = path.read_text(encoding="utf-8").splitlines()
        title = lines[0].removeprefix("# ") if lines else path.parent.name
        name = title.removeprefix(f"{assignment_name}: ")
        for number, question, body in _sections(lines):
            if body and body[0].startswith("Essay,"):
                if text := _answer_text(body[1:]):
                    answers.append(Answer(f"{name} ({course_label})", number, question, text))
    return answers


def _sections(lines: list[str]) -> list[tuple[int, str, list[str]]]:
    sections: list[tuple[int, str, list[str]]] = []
    for line in lines:
        if heading := _HEADING.match(line):
            sections.append((int(heading["number"]), heading["name"], []))
        elif sections and line.strip():
            sections[-1][2].append(line)
    return sections


def _answer_text(lines: list[str]) -> str:
    """A section's answer: past the quoted question, up to any comment on it."""
    answer: list[str] = []
    for line in lines:
        if line == COMMENT:
            break
        if answer or not line.startswith(">"):  # the question is quoted above the answer
            answer.append(line)
    text = "\n".join(answer)
    return "" if text == "(no answer)" else text


def find_matches(answers: list[Answer], threshold: float = DEFAULT_THRESHOLD) -> list[MatchGroup]:
    """Every pair of answers to the same question whose overlap is at least
    ``threshold``, grouped so students linked through any pair share a group."""
    by_question: dict[str, list[Answer]] = {}
    for a in answers:  # by name: each Course may order the questions differently
        by_question.setdefault(a.question, []).append(a)
    groups: list[MatchGroup] = []
    for question in sorted(by_question, key=lambda q: min(a.number for a in by_question[q])):
        same = by_question[question]
        number = min(a.number for a in same)
        shingles = {a.student: _shingles(a.text) for a in same}
        pairs = [
            Pair(a.student, b.student, overlap)
            for a, b in combinations(same, 2)
            if (overlap := _overlap(shingles[a.student], shingles[b.student])) >= threshold
        ]
        for students in _linked(pairs):
            groups.append(
                MatchGroup(
                    number,
                    same[0].question,
                    students,
                    sorted((p for p in pairs if p.first in students), key=lambda p: -p.overlap),
                )
            )
    return groups


def _shingles(text: str) -> set[tuple[str, ...]]:
    words = _WORD.findall(text.lower())
    return {tuple(words[i : i + SHINGLE_WORDS]) for i in range(len(words) - SHINGLE_WORDS + 1)}


def _overlap(a: set[tuple[str, ...]], b: set[tuple[str, ...]]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def _linked(pairs: list[Pair]) -> list[list[str]]:
    """The students joined by the pairs, one sorted list per connected group."""
    parent: dict[str, str] = {}

    def root(s: str) -> str:
        while parent.setdefault(s, s) != s:
            s = parent[s]
        return s

    for p in pairs:
        parent[root(p.first)] = root(p.second)
    members: dict[str, list[str]] = {}
    for s in parent:
        members.setdefault(root(s), []).append(s)
    return sorted(sorted(m) for m in members.values())


def report(groups: list[MatchGroup], assignment_name: str, threshold: float, compared: int) -> str:
    """The listed pairs as Markdown, for Claude to read and Brad to decide on."""
    lines = [
        f"# Matching answers check: {assignment_name}",
        "",
        f"Compared {compared} essay answers. Listed: every pair whose overlap is at least {threshold:g}, "
        f"the share of the shorter answer's {SHINGLE_WORDS}-word runs that the other answer also has. "
        "Read each pair before calling it Matching answers: two answers can share wording for innocent reasons.",
    ]
    if not groups:
        lines += ["", "No pairs over the threshold."]
    for number in sorted({g.number for g in groups}):
        lines += ["", f"## Question {number}: {next(g.question for g in groups if g.number == number)}"]
        for i, g in enumerate((g for g in groups if g.number == number), start=1):
            lines += ["", f"### Group {i}: {len(g.students)} students", "", *(f"- {s}" for s in g.students), ""]
            lines += ["| Pair | Overlap |", "| --- | --- |"]
            lines += [f"| {p.first} and {p.second} | {p.overlap:.2f} |" for p in g.pairs]
    return "\n".join(lines) + "\n"
