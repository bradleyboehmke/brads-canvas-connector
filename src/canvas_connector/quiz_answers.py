"""A quiz attempt's answers as readable Markdown: one section per question, in
quiz order, with the question, its points and the answer in plain text."""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from typing import Any


def render_answers(
    questions: list[dict[str, Any]],
    answers: list[dict[str, Any]],
    uploads: Mapping[int, list[str]],
    attempt: object,
    score: float | None,
    points_possible: float | None,
) -> str:
    """The attempt's answers, after a line giving its attempt and score.
    ``uploads`` names the saved files for each file-upload question id."""
    by_question = {int(a["question_id"]): a for a in answers}
    scored = f"score {score:g} of {points_possible or 0:g}" if score is not None else "not scored yet"
    sections = [f"Attempt {attempt}, {scored}."]
    for number, question in enumerate(questions, start=1):
        answer = by_question.get(int(question["id"]), {})
        sections.append(_section(number, question, answer, uploads.get(int(question["id"]), [])))
    return "\n\n".join(sections) + "\n"


def plain(markup: str) -> str:
    """Canvas HTML as plain text: paragraphs and line breaks kept, tags dropped."""
    text = re.sub(r"(?i)<br\s*/?>", "\n", markup)
    text = re.sub(r"(?i)</(p|div|h\d)>", "\n\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    text = re.sub(r"(?i)</li>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ")
    lines = [line.strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _section(number: int, question: dict[str, Any], answer: dict[str, Any], uploads: list[str]) -> str:
    kind = str(question.get("question_type") or "").removesuffix("_question").replace("_", " ").capitalize()
    possible = float(question.get("points_possible") or 0)
    points = f"point{'' if possible == 1 else 's'}"
    if is_hand_graded(question) and not is_scored(answer):
        scored = f"{kind}, not scored yet, out of {possible:g} {points}."
    else:
        scored = f"{kind}, {float(answer.get('points') or 0):g} of {possible:g} {points}."
    parts = [
        f"## Question {number}: {plain(str(question.get('question_name') or ''))}",
        scored,
        _quoted(plain(str(question.get("question_text") or ""))) or "> (no question text)",
        _escape_headings(_answer(question, answer, uploads)) or "(no answer)",
    ]
    if comment := str(answer.get("more_comments") or "").strip():
        parts += [COMMENT, _quoted(comment)]
    return "\n\n".join(parts)


COMMENT = "Comment:"  # the line before a question's comment, which is quoted under it
HAND_GRADED = ("essay_question", "file_upload_question")


def is_hand_graded(question: dict[str, Any]) -> bool:
    """A question Canvas can't score by itself, so a person scores it."""
    return question.get("question_type") in HAND_GRADED


def is_scored(answer: dict[str, Any]) -> bool:
    """Whether someone has scored the answer: Canvas marks a Hand-graded answer
    nobody has scored yet as 'undefined', even though its points read 0, and
    sends nothing for a question the student skipped."""
    return answer.get("correct") not in (None, "undefined")


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.splitlines())


def _escape_headings(text: str) -> str:
    """A student's line that starts with '#' kept as text, so the only
    headings in the file are the questions'."""
    return re.sub(r"(?m)^#", r"\\#", text)


def _answer(question: dict[str, Any], answer: dict[str, Any], uploads: list[str]) -> str:
    kind = question.get("question_type")
    choices = question.get("answers") or []
    if kind == "file_upload_question":
        return "\n".join(uploads)
    if kind in ("multiple_choice_question", "true_false_question"):
        chosen = next((c for c in choices if c.get("id") == answer.get("answer_id")), None)
        return plain(str(chosen.get("text") or "")) if chosen else ""
    if kind == "multiple_answers_question":
        return "\n".join(f"- {plain(str(c.get('text') or ''))}" for c in choices if answer.get(f"answer_{c['id']}") == "1")
    if kind == "matching_question":
        matches = {str(m["match_id"]): plain(str(m.get("text") or "")) for m in question.get("matches") or []}
        pairs = [(plain(str(c.get("left") or "")), matches.get(str(answer.get(f"answer_{c['id']}")))) for c in choices]
        return "\n".join(f"- {left}: {right}" for left, right in pairs if right)
    return plain(str(answer.get("text") or ""))
