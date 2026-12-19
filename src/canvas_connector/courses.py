"""The Course resolver: turns short names like ``bana4080-001`` into Canvas Courses.

A Course's Term and Part of term come from the tag at the start of its Canvas
name, e.g. ``(26FS-Full) DATA MINING AND ANALYSIS (002)``. Its course number and section
come from the end of its course code, e.g. ``2268-1_22BANA4080002``. A Course
whose name or code contains "sandbox" is a Sandbox, named by its title.
Courses that fit neither pattern are ignored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo
from typing import Any

from canvas_connector.client import CanvasClient

SEASON_ORDER = {"SS": 1, "SU": 2, "FS": 3}
EASTERN = ZoneInfo("America/New_York")
# When each season's Courses are active, as (month, day) from and to, in
# Eastern time (Brad's call). Summer Courses are never active: he doesn't teach summer.
ACTIVE_SEASONS = {"FS": ((8, 15), (12, 31)), "SS": ((1, 4), (5, 15))}
_TERM = r"\d{2}(?:FS|SS|SU)"
_TERM_RE = re.compile(rf"^{_TERM}$", re.IGNORECASE)
_NAME_TAG_RE = re.compile(rf"\(({_TERM})(?:-([A-Za-z0-9]+))?\)", re.IGNORECASE)
_ANY_TERM_RE = re.compile(rf"(?<![0-9A-Za-z])({_TERM})(?![0-9A-Za-z])", re.IGNORECASE)
_NUMBER_RE = re.compile(r"([A-Za-z]{2,5})[\s_-]*(\d{4})[\s_-]*(\d{3})(?!\d)")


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
    part_of_term: str | None = None  # e.g. "Full", "1st", "2nd"
    offering: str | None = None  # e.g. "bana4080"
    section: str | None = None  # e.g. "002"
    is_sandbox: bool = False

    @property
    def short_name(self) -> str:
        if self.is_sandbox:
            return slug(self.name)
        return f"{self.offering}-{self.section}"

    @property
    def qualified_name(self) -> str:
        """The short name plus the Part of term, e.g. "bana7025-002-2nd", to tell
        apart Courses that share a name in one Term."""
        if self.part_of_term is None:
            return self.short_name
        return f"{self.short_name}-{self.part_of_term.lower()}"

    def describe(self) -> str:
        return f"{self.qualified_name} (Canvas id {self.id}): {self.name}"


def offering_key(course: Course) -> tuple[str | None, str | None, str | None]:
    """The Courses of one Offering that run together: same Term, course number and Part of term."""
    return (course.term, course.offering, course.part_of_term)


def parse_course(raw: dict[str, Any]) -> Course | None:
    """Read a Canvas course record; None if it is neither a Term Course nor a Sandbox."""
    name = str(raw.get("name") or "")
    code = str(raw.get("course_code") or "")
    sis_id = str(raw.get("sis_course_id") or "")
    course_id = int(raw["id"])
    published = raw.get("workflow_state") in ("available", "completed")
    if "sandbox" in f"{name} {code}".lower():
        return Course(course_id, name, code, published, is_sandbox=True)
    term, part_of_term = _find_term(name, code, sis_id)
    number = _NUMBER_RE.search(code) or _NUMBER_RE.search(sis_id)
    if term is None or number is None:
        return None
    subject, digits, section = number.groups()
    return Course(
        course_id,
        name,
        code,
        published,
        term=term,
        part_of_term=part_of_term,
        offering=f"{subject.lower()}{digits}",
        section=section,
    )


def normalize_term(term: str) -> str:
    if not _TERM_RE.match(term.strip()):
        raise ValueError(f"'{term}' is not a Term. Write it as a short code like 26FS, 27SS or 27SU.")
    return term.strip().upper()


def term_is_active(term: str, today: date) -> bool:
    window = ACTIVE_SEASONS.get(term[2:])
    if window is None:
        return False
    year = 2000 + int(term[:2])
    (m1, d1), (m2, d2) = window
    return date(year, m1, d1) <= today <= date(year, m2, d2)


def term_of(day: date) -> str | None:
    """The Term whose active season holds ``day`` (e.g. 27SS for Feb 8, 2027), if any."""
    for season in ACTIVE_SEASONS:
        term = f"{day.year % 100:02d}{season}"
        if term_is_active(term, day):
            return term
    return None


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

    def active(self, now: datetime, term: str | None = None) -> list[Course]:
        """The Courses running now: Fall Courses Aug 15 to Dec 31, Spring Courses
        Jan 4 to May 15 (Eastern time), never Summer. With a Term, all of that
        Term's Courses whatever the date. Never Sandboxes."""
        real = [c for c in self._courses if not c.is_sandbox and c.term]
        if term is not None:
            term = normalize_term(term)
            chosen = [c for c in real if c.term == term]
        else:
            today = now.astimezone(EASTERN).date()
            chosen = [c for c in real if term_is_active(c.term or "", today)]
        return sorted(chosen, key=lambda c: (c.qualified_name, c.id))

    def every_term(self) -> list[Course]:
        """Every Course in every Term, never Sandboxes."""
        return sorted((c for c in self._courses if not c.is_sandbox and c.term), key=lambda c: (c.qualified_name, c.id))

    def courses(self, term: str | None = None) -> list[Course]:
        """The Term's Courses, sorted by name, followed by every Sandbox."""
        term = self.term_or_default(term)
        in_term = sorted(
            (c for c in self._courses if c.term == term),
            key=lambda c: (c.short_name, c.part_of_term or "", c.id),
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


def _find_term(*texts: str) -> tuple[str | None, str | None]:
    """The Term and Part of term, preferring a tag like "(26FS-1st)"."""
    for text in texts:
        if match := _NAME_TAG_RE.search(text):
            return match.group(1).upper(), match.group(2)
    for text in texts:
        if match := _ANY_TERM_RE.search(text):
            return match.group(1).upper(), None
    return None, None


def slug(text: str) -> str:
    without_apostrophes = re.sub(r"['’]", "", text.lower())
    return re.sub(r"[^a-z0-9]+", "-", without_apostrophes).strip("-")
