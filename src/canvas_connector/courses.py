"""The Course resolver: turns short names like ``bana4080-001`` into Canvas Courses.

A Course's Term comes from the tag at the start of its Canvas name, e.g.
``(26FS-Full) DATA MINING AND ANALYSIS (002)``. Its course number and section
come from the end of its course code, e.g. ``2268-1_22BANA4080002``. A Course
whose name or code contains "sandbox" is a Sandbox, named by its title.
Courses that fit neither pattern are ignored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from canvas_connector.client import CanvasClient

SEASON_ORDER = {"SS": 1, "SU": 2, "FS": 3}
_TERM = r"\d{2}(?:FS|SS|SU)"
_TERM_RE = re.compile(rf"^{_TERM}$", re.IGNORECASE)
_NAME_TAG_RE = re.compile(rf"\(({_TERM})(?:-[A-Za-z0-9]+)?\)", re.IGNORECASE)
_ANY_TERM_RE = re.compile(rf"(?<![0-9A-Za-z])({_TERM})(?![0-9A-Za-z])", re.IGNORECASE)
_NUMBER_RE = re.compile(r"([A-Za-z]{2,5})[\s_-]*(\d{4})[\s_-]*(\d{3})(?!\d)")
_SESSION_TAG_RE = re.compile(r"^\(([^)]*)\)")


class ResolutionError(LookupError):
    """A name did not resolve to the Course(s) a command needs."""


class CourseNotFound(ResolutionError):
    pass


class AmbiguousCourse(ResolutionError):
    pass


@dataclass(frozen=True)
class Course:
    id: int
    name: str
    course_code: str
    published: bool
    term: str | None = None
    offering: str | None = None  # e.g. "bana4080"
    section: str | None = None  # e.g. "002"
    is_sandbox: bool = False

    @property
    def short_name(self) -> str:
        if self.is_sandbox:
            return _slug(self.name)
        return f"{self.offering}-{self.section}"

    @property
    def qualified_name(self) -> str:
        """The short name plus the session, e.g. "bana7025-002-2nd", to tell apart
        Courses that share a name in one Term."""
        _, _, part = self.session.partition("-")
        if self.is_sandbox or not part:
            return self.short_name
        return f"{self.short_name}-{part.lower()}"

    @property
    def session(self) -> str:
        """The tag Canvas shows before the title, e.g. "26FS-1st"."""
        match = _SESSION_TAG_RE.match(self.name)
        return match.group(1) if match else (self.term or "")

    def describe(self) -> str:
        return f"{self.qualified_name} (Canvas id {self.id}): {self.name}"


def parse_course(raw: dict[str, Any]) -> Course | None:
    """Read a Canvas course record; None if it is neither a Term Course nor a Sandbox."""
    name = str(raw.get("name") or "")
    code = str(raw.get("course_code") or "")
    sis_id = str(raw.get("sis_course_id") or "")
    course_id = int(raw["id"])
    published = raw.get("workflow_state") in ("available", "completed")
    if "sandbox" in f"{name} {code}".lower():
        return Course(course_id, name, code, published, is_sandbox=True)
    term = _find_term(name, code, sis_id)
    number = _NUMBER_RE.search(code) or _NUMBER_RE.search(sis_id)
    if term is None or number is None:
        return None
    subject, digits, section = number.groups()
    return Course(course_id, name, code, published, term=term, offering=f"{subject.lower()}{digits}", section=section)


def normalize_term(term: str) -> str:
    if not _TERM_RE.match(term.strip()):
        raise ValueError(f"'{term}' is not a Term. Write it as a short code like 26FS, 27SS or 27SU.")
    return term.strip().upper()


def term_sort_key(term: str) -> tuple[int, int]:
    return int(term[:2]), SEASON_ORDER[term[2:]]


class CourseCatalog:
    """Every Course I teach, as read once from Canvas."""

    def __init__(self, courses: list[Course]) -> None:
        self._courses = courses

    @classmethod
    def load(cls, client: CanvasClient) -> CourseCatalog:
        raw = client.get_all(
            "/courses",
            {
                "enrollment_type": "teacher",
                "state[]": ["available", "unpublished", "completed"],
            },
        )
        parsed = (parse_course(r) for r in raw)
        return cls([c for c in parsed if c is not None])

    def default_term(self) -> str:
        """The latest Term with at least one published Course."""
        terms = {c.term for c in self._courses if c.term and c.published}
        if not terms:
            raise CourseNotFound("None of your Courses are published yet. Choose a Term with --term (e.g. --term 27SS).")
        return max(terms, key=term_sort_key)

    def courses(self, term: str | None = None) -> list[Course]:
        """The Term's Courses, sorted by name, followed by every Sandbox."""
        term = self.term_or_default(term)
        in_term = sorted(
            (c for c in self._courses if c.term == term),
            key=lambda c: (c.short_name, c.session, c.id),
        )
        sandboxes = sorted((c for c in self._courses if c.is_sandbox), key=lambda c: c.short_name)
        return in_term + sandboxes

    def resolve(self, ref: str, term: str | None = None) -> list[Course]:
        """A Course, Offering or Sandbox name, resolved to one or more Courses."""
        term = self.term_or_default(term)
        key = ref.strip().lower()
        candidates = self.courses(term)
        matches = [c for c in candidates if key in (c.short_name, c.qualified_name)]
        if not matches:
            matches = [c for c in candidates if not c.is_sandbox and c.offering == key]
        if not matches:
            known = sorted({c.short_name for c in candidates} | {c.offering for c in candidates if c.offering})
            raise CourseNotFound(
                f"No Course or Offering named '{ref}' in {term}. Known names: {', '.join(known) or 'none'}."
            )
        return matches

    def resolve_one(self, ref: str, term: str | None = None) -> Course:
        """Like resolve, but the command needs exactly one Course."""
        matches = self.resolve(ref, term)
        if len(matches) > 1:
            listing = "\n".join(f"  - {c.describe()}" for c in matches)
            raise AmbiguousCourse(
            f"'{ref}' matches {len(matches)} Courses; this command needs one. Use one of these names:\n{listing}"
        )
        return matches[0]

    def term_or_default(self, term: str | None) -> str:
        """The given Term in its standard form, or the default Term."""
        return normalize_term(term) if term else self.default_term()


def _find_term(*texts: str) -> str | None:
    for text in texts:
        if match := _NAME_TAG_RE.search(text):
            return match.group(1).upper()
    for text in texts:
        if match := _ANY_TERM_RE.search(text):
            return match.group(1).upper()
    return None


def _slug(text: str) -> str:
    without_apostrophes = re.sub(r"['’]", "", text.lower())
    return re.sub(r"[^a-z0-9]+", "-", without_apostrophes).strip("-")
