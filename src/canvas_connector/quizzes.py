"""Quizzes: merge a student quiz file with its private Answer key into a
Classic Quiz, checking each against the other first.

A quiz file is a `# ` title, a header of settings (`**Points:**`,
`**Time limit:**`, `**Attempts:**`), then questions headed
`**Question N** — *Type*`. The Answer key mirrors it, marking each correct
option, accepted answer, number or pairing with ✅.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from canvas_connector.markup import ImageSource, read_source, to_html, to_inline_html

QUESTION = re.compile(r"^\*\*Question\s+(\d+)\*\*\s*[—–-]+\s*\*([^*]+)\*(.*)$")
CORRECT = "✅"

TYPES = {
    "true/false": "true_false_question",
    "multiple choice": "multiple_choice_question",
    "multiple select": "multiple_answers_question",
    "multiple answer": "multiple_answers_question",
    "multiple answers": "multiple_answers_question",
    "fill in the blank": "short_answer_question",
    "short answer": "short_answer_question",
    "numeric": "numerical_question",
    "numerical": "numerical_question",
    "essay": "essay_question",
    "match each": "matching_question",
    "matching": "matching_question",
}
WITH_OPTIONS = {"true_false_question", "multiple_choice_question", "multiple_answers_question"}


class QuizProblems(ValueError):
    """A quiz and its Answer key that don't fit together: every problem, so
    they can all be fixed at once. Nothing is pushed while any remain."""

    def __init__(self, problems: list[str], quiz_name: str) -> None:
        self.problems = problems
        count = f"{len(problems)} problem{'s' if len(problems) != 1 else ''}"
        super().__init__(
            f"{count} in {quiz_name} and its Answer key; nothing was pushed:\n" + "\n".join(f"  - {p}" for p in problems)
        )


def is_quiz(text: str) -> bool:
    return any(QUESTION.match(line) for line in text.splitlines())


@dataclass(frozen=True)
class Block:
    """One question as written: its number, type label, text and list items."""

    number: int
    label: str
    text: str  # markdown, without the list items
    options: list[str] = field(default_factory=list)  # bulleted items, as written
    items: list[str] = field(default_factory=list)  # a matching question's numbered items, matched to lettered options
    note: str = ""  # anything after the type label, such as a key's "(2 correct)"

    @property
    def type(self) -> str | None:
        return TYPES.get(self.label.strip().lower())


@dataclass(frozen=True)
class Question:
    block: Block
    points: float
    answers: list[dict[str, Any]]
    distractors: list[str]  # a matching question's options that match nothing

    def payload(self, image_source: ImageSource | None) -> dict[str, Any]:
        question: dict[str, Any] = {
            "question_name": f"Question {self.block.number}",
            "question_text": to_html(self.block.text, image_source),
            "question_type": self.block.type,
            "points_possible": self.points,
            "answers": self.answers,
        }
        if self.block.type in ("multiple_choice_question", "multiple_answers_question"):
            # Options may hold code or images, so they go as HTML too.
            question["answers"] = [{**a, "answer_html": to_inline_html(a["answer_text"], image_source)} for a in self.answers]
        if self.block.type == "matching_question":
            question["matching_answer_incorrect_matches"] = "\n".join(self.distractors)
        return question


@dataclass(frozen=True)
class Quiz:
    title: str
    description: str  # markdown
    time_limit: int | None
    allowed_attempts: int
    scoring_policy: str
    questions: list[Question]

    def settings(self, image_source: ImageSource | None) -> dict[str, Any]:
        """The quiz's settings for Canvas. Never any dates: those stay under Brad's control."""
        return {
            "title": self.title,
            "description": to_html(self.description, image_source),
            "quiz_type": "assignment",
            "time_limit": self.time_limit,
            "allowed_attempts": self.allowed_attempts,
            "scoring_policy": self.scoring_policy,
        }


def answer_key_path(quiz: Path) -> Path:
    """Where a quiz's Answer key usually lives: `instructor/answer-keys/<name>-key.md` in its Course repo."""
    for parent in quiz.resolve().parents:
        if (parent / ".git").exists():
            return parent / "instructor" / "answer-keys" / f"{quiz.stem}-key.md"
    raise LookupError(f"{quiz.name} isn't in a Course repo, so there's no usual place for its Answer key. Give it with --key.")


def read_quiz(quiz_text: str, quiz_name: str, key_text: str) -> Quiz:
    """Merge a quiz with its Answer key. Any mismatch stops it, listing every problem."""
    source = read_source(quiz_text, quiz_name)
    preamble, blocks = _split(source.body)
    _, key_blocks = _split(key_text)
    problems: list[str] = []
    keyed = {b.number: b for b in key_blocks}
    for number in sorted(set(keyed) - {b.number for b in blocks}):
        problems.append(f"Question {number}: in the Answer key but not in the quiz")
    points = _points(preamble, len(blocks), problems)
    questions = []
    for block in blocks:
        key = keyed.get(block.number)
        if key is None:
            problems.append(f"Question {block.number}: missing from the Answer key")
            continue
        found = _question(block, key, points, problems)
        if found is not None:
            questions.append(found)
    if problems:
        raise QuizProblems(problems, quiz_name)
    return Quiz(
        title=source.title,
        description=preamble,
        time_limit=_time_limit(preamble),
        allowed_attempts=_attempts(preamble),
        scoring_policy=_scoring_policy(preamble),
        questions=questions,
    )


def _split(body: str) -> tuple[str, list[Block]]:
    """The text before the first question, and each question."""
    lines = body.splitlines()
    starts = [i for i, line in enumerate(lines) if QUESTION.match(line)]
    if not starts:
        return body, []
    preamble = "\n".join(line for line in lines[: starts[0]] if line.strip() != "---").strip()
    blocks = []
    for start, end in zip(starts, [*starts[1:], len(lines)]):
        match = QUESTION.match(lines[start])
        assert match is not None
        blocks.append(_block(int(match.group(1)), match.group(2), lines[start + 1 : end], match.group(3).strip()))
    return preamble, blocks


_OPTION = re.compile(r"^[-*]\s+(.*)$")
_NUMBERED = re.compile(r"^\d+\.\s+(.*)$")
_LABEL = re.compile(r"^\*\*[^*]+:\*\*\s*$")


def _block(number: int, label: str, lines: list[str], note: str) -> Block:
    lines = [line for line in lines if line.strip() != "---"]
    first_item = next((i for i, line in enumerate(lines) if _OPTION.match(line) or _NUMBERED.match(line)), len(lines))
    items = [line.strip() for line in lines[first_item:] if line.strip()]
    if any(not (_OPTION.match(i) or _NUMBERED.match(i) or _LABEL.match(i)) for i in items):
        # The list sits mid-question, so it is part of the text.
        first_item, items = len(lines), []
    text = "\n".join(line for line in lines[:first_item] if not _LABEL.match(line.strip())).strip()
    options = [m.group(1).strip() for i in items if (m := _OPTION.match(i))]
    numbered = [m.group(1).strip() for i in items if (m := _NUMBERED.match(i))]
    return Block(number, label, text, options, numbered, note)


def _question(block: Block, key: Block, points: float, problems: list[str]) -> Question | None:
    where = f"Question {block.number}"
    kind = block.type
    if kind is None:
        problems.append(f"{where}: unknown question type '{block.label}'")
        return None
    if key.type != kind:
        problems.append(f"{where}: the quiz says {block.label.strip()} but the Answer key says {key.label.strip()}")
    if key.text and _words(key.text) not in _words(block.text):
        problems.append(f"{where}: the Answer key's question text isn't in the quiz's question")
    count = len(problems)
    answers: list[dict[str, Any]] = []
    distractors: list[str] = []
    if kind in WITH_OPTIONS:
        answers = _choices(block, key, kind, where, problems)
    elif kind == "short_answer_question":
        accepted = _marked(key)
        if not accepted:
            problems.append(f"{where}: the Answer key gives no accepted answer")
        if any("(also" in a.lower() for a in accepted):
            problems.append(f"{where}: put each accepted answer on its own ✅ line, not '(also: …)'")
        answers = [{"answer_text": _before_note(a), "answer_weight": 100} for a in accepted]
    elif kind == "numerical_question":
        answers = _numbers(key, where, problems)
    elif kind == "matching_question":
        answers, distractors = _pairs(block, key, where, problems)
    return Question(block, points, answers, distractors) if len(problems) == count else None


def _choices(block: Block, key: Block, kind: str, where: str, problems: list[str]) -> list[dict[str, Any]]:
    options = block.options or (["True", "False"] if kind == "true_false_question" else [])
    correct: set[str] = set()
    seen: set[str] = set()
    for item in key.options:
        marked = item.startswith(CORRECT)
        written = item.removeprefix(CORRECT).strip()
        option = _matching_option(written, options)
        if option is None:
            problems.append(f"{where}: the Answer key's option '{_before_note(written)}' isn't in the quiz")
            continue
        seen.add(option)
        if marked:
            correct.add(option)
    for option in options:
        if option not in seen:
            problems.append(f"{where}: the quiz's option '{option}' isn't in the Answer key")
    if not correct:
        problems.append(f"{where}: the Answer key marks no correct option")
    elif (stated := re.search(r"(\d+)\s+correct", key.note)) and int(stated.group(1)) != len(correct):
        problems.append(f"{where}: the Answer key says {stated.group(1)} correct but marks {len(correct)}")
    elif kind != "multiple_answers_question" and len(correct) > 1:
        problems.append(f"{where}: the Answer key marks {len(correct)} correct options; a {block.label.strip()} question has one")
    if kind == "true_false_question":
        return [{"answer_text": o, "answer_weight": 100 if o in correct else 0} for o in options]
    return [{"answer_text": o, "answer_weight": 100 if o in correct else 0} for o in options]


def _matching_option(written: str, options: list[str]) -> str | None:
    """The quiz option a key line names: the line is the option, perhaps
    followed by ` — a note`. The longest such option wins."""
    fits = [o for o in options if written == o or written.startswith(o + " — ") or written.startswith(o + " - ")]
    return max(fits, key=len) if fits else None


def _words(text: str) -> str:
    return " ".join(text.split())


def _marked(key: Block) -> list[str]:
    return [o.removeprefix(CORRECT).strip() for o in key.options if o.startswith(CORRECT)]


def _before_note(text: str) -> str:
    return re.split(r"\s+[—–]\s+", text, maxsplit=1)[0].strip()


_NUMBER = re.compile(r"^(-?\d+(?:\.\d+)?)\s*(?:(?:±|\+/-)\s*(\d+(?:\.\d+)?))?$")


def _numbers(key: Block, where: str, problems: list[str]) -> list[dict[str, Any]]:
    marked = _marked(key)
    if not marked:
        problems.append(f"{where}: the Answer key gives no accepted number")
    answers = []
    for item in marked:
        match = _NUMBER.match(_before_note(item).strip("`"))
        if match is None:
            problems.append(f"{where}: can't read '{item}' as a number, such as 42 or 42 ± 0.5")
            continue
        answers.append(
            {
                "numerical_answer_type": "exact_answer",
                "answer_exact": float(match.group(1)),
                "answer_error_margin": float(match.group(2) or 0),
                "answer_weight": 100,
            }
        )
    return answers


_PAIR = re.compile(r"^(\d+)\s*(?:→|->)\s*([A-Za-z])\b")
_LETTERED = re.compile(r"^([A-Za-z])[.)]\s+(.*)$")


def _pairs(block: Block, key: Block, where: str, problems: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    right: dict[str, str] = {}
    for option in block.options:
        match = _LETTERED.match(option)
        if match is None:
            problems.append(f"{where}: the option '{option}' needs a letter, such as 'A. {option}'")
        else:
            right[match.group(1).upper()] = match.group(2).strip()
    pairs: dict[int, str] = {}
    for item in _marked(key):
        match = _PAIR.match(item)
        if match is None:
            problems.append(f"{where}: can't read '{item}' as a pairing, such as 1 → B")
            continue
        number, letter = int(match.group(1)), match.group(2).upper()
        if not 1 <= number <= len(block.items):
            problems.append(f"{where}: the Answer key matches {number}, which isn't an item")
        elif letter not in right:
            problems.append(f"{where}: the Answer key matches {number} to {letter}, which isn't an option")
        elif number in pairs:
            problems.append(f"{where}: the Answer key matches {number} twice")
        else:
            pairs[number] = letter
    for number in range(1, len(block.items) + 1):
        if number not in pairs and not any(p.startswith(f"{where}: the Answer key matches {number} ") for p in problems):
            problems.append(f"{where}: the Answer key doesn't match item {number}")
    answers = [
        {"answer_match_left": _plain_text(block.items[n - 1]), "answer_match_right": _plain_text(right[letter]), "answer_weight": 100}
        for n, letter in sorted(pairs.items())
    ]
    used = set(pairs.values())
    return answers, [_plain_text(text) for letter, text in right.items() if letter not in used]


def _plain_text(markdown: str) -> str:
    """A matching item as Canvas shows it: plain text, so no code or bold marks."""
    return re.sub(r"`|\*\*", "", markdown).strip()


def _setting(preamble: str, name: str) -> str | None:
    match = re.search(rf"^\*\*{name}:\*\*\s*(.+?)\s*$", preamble, re.MULTILINE | re.IGNORECASE)
    return match.group(1) if match else None


def _points(preamble: str, questions: int, problems: list[str]) -> float:
    """Each question's points: from `(N pt per question)`, else the total shared evenly, else 1."""
    text = _setting(preamble, "Points")
    if text is None:
        return 1.0
    per = re.search(r"(\d+(?:\.\d+)?)\s*pts?\.?\s+(?:per|each)", text)
    total = re.match(r"(\d+(?:\.\d+)?)", text)
    if per:
        each = float(per.group(1))
        if total and per.start() != total.start() and float(total.group(1)) != each * questions:
            problems.append(
                f"The quiz says {total.group(1)} points at {per.group(1)} per question, "
                f"but has {questions} questions ({each * questions:g} points)"
            )
        return each
    if total and questions:
        return float(total.group(1)) / questions
    return 1.0


def _time_limit(preamble: str) -> int | None:
    text = _setting(preamble, "Time limit")
    match = re.match(r"(\d+)\s*min", text or "")
    return int(match.group(1)) if match else None


def _attempts(preamble: str) -> int:
    text = (_setting(preamble, "Attempts") or "").lower()
    if "unlimited" in text:
        return -1
    match = re.search(r"\d+", text)
    return int(match.group(0)) if match else 1


def _scoring_policy(preamble: str) -> str:
    text = (_setting(preamble, "Attempts") or "").lower()
    if "average" in text:
        return "keep_average"
    if "latest" in text or "most recent" in text or "last" in text:
        return "keep_latest"
    return "keep_highest"


_QUIZ_SETTINGS = ("title", "description", "quiz_type", "time_limit", "allowed_attempts", "scoring_policy")
_ANSWER_FIELDS = {
    "text": ("answer_text", "text"),
    "html": ("answer_html", "html"),
    "weight": ("answer_weight", "weight"),
    "left": ("answer_match_left", "left"),
    "right": ("answer_match_right", "right"),
    "exact": ("answer_exact", "exact"),
    "margin": ("answer_error_margin", "margin"),
}


def quiz_summary(settings: dict[str, Any], questions: list[dict[str, Any]]) -> str:
    """A quiz as text, the same whether read from what the connector sends or
    from what Canvas returns, so two versions can be compared line by line."""
    ordered = sorted(questions, key=lambda q: q.get("position") or 0)
    summary = {
        **{name: _plain(settings.get(name)) for name in _QUIZ_SETTINGS},
        "questions": [
            {
                "name": q.get("question_name"),
                "type": q.get("question_type"),
                "points": _plain(q.get("points_possible")),
                "text": q.get("question_text"),
                "answers": [_answer(a) for a in q.get("answers") or []],
                "other options": q.get("matching_answer_incorrect_matches") or None,
            }
            for q in ordered
        ],
    }
    return json.dumps(summary, indent=2, ensure_ascii=False)


def _answer(raw: dict[str, Any]) -> dict[str, Any]:
    answer = {}
    for name, keys in _ANSWER_FIELDS.items():
        value = next((raw[k] for k in keys if raw.get(k) not in (None, "")), None)
        if value is not None:
            answer[name] = _plain(value)
    return answer


def _plain(value: Any) -> Any:
    """Numbers as floats, so Canvas's 1 and the connector's 1.0 compare equal."""
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else value
