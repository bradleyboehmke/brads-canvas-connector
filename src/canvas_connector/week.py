"""The Week ahead: one Monday report of the calendar week across every active
Course, grouped by Offering. The sources gather each Course's work from Canvas;
this module turns what they gathered into the report, without calling Canvas."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from canvas_connector.courses import EASTERN, Course, offering_key
from canvas_connector.digest import course_labels, stamp
from canvas_connector.digest_sources import Item
from canvas_connector.roster import Student
from canvas_connector.todos import Todo, group_todos

WEEK = timedelta(days=7)


@dataclass(frozen=True)
class Work:
    """Something with a due date in a Course: an assignment, a graded quiz or a graded discussion."""

    id: int
    title: str
    due: datetime | None
    url: str
    hidden: str = ""  # why students can't see it, e.g. "unpublished"; empty when they can
    needs_grading: int = 0  # submissions waiting for a score from Staff
    unreleased: int = 0  # scores given but not yet Released
    peer_reviews: tuple[int, int] | None = None  # (not done, assigned) when peer reviewed
    missing: tuple[Student, ...] = ()  # students Canvas marks missing, never excused ones or the Test Student


@dataclass(frozen=True)
class Posting:
    """An announcement, posted or scheduled."""

    title: str
    when: datetime
    url: str


@dataclass
class CourseWeek:
    """What the sources gathered from one Course."""

    course: Course
    work: list[Work] = field(default_factory=list)
    announcements: list[Posting] = field(default_factory=list)
    unanswered: list[Item] = field(default_factory=list)  # Open Forum posts no Staff member answered, not cleared
    error: str = ""  # set when the Course couldn't be read; then nothing else is


@dataclass(frozen=True)
class Unread:
    """An inbox conversation Brad hasn't read whose last message is over two days old."""

    who: str
    subject: str
    last: datetime
    course: Course | None
    url: str


@dataclass
class WeekAhead:
    start: datetime
    end: datetime
    now: datetime
    courses: list[Course]
    todos: list[Todo]
    unread: list[Unread]
    # [(heading, [(group label, lines)])], in report order
    sections: list[tuple[str, list[tuple[str, list[str]]]]] = field(default_factory=list)
    # (Course, "this week" | "next week", that week's Monday) with no announcement posting
    gaps: list[tuple[Course, str, datetime]] = field(default_factory=list)


def week_bounds(day: date) -> tuple[datetime, datetime]:
    """Monday 00:00 to the next Monday 00:00, Eastern, of the week containing ``day``."""
    monday = day - timedelta(days=day.weekday())
    start = datetime.combine(monday, time(0), tzinfo=EASTERN)
    return start, datetime.combine(monday + WEEK, time(0), tzinfo=EASTERN)


def when(moment: datetime) -> str:
    local = moment.astimezone(EASTERN)
    return f"{local:%a %b} {local.day} {local.hour % 12 or 12}:{local:%M %p}"


# --- Offerings ---


@dataclass
class _Group:
    """The Courses of one Offering (and Part of term) in this run."""

    label: str
    weeks: list[CourseWeek]

    def tag(self, cw: CourseWeek) -> str:
        return cw.course.section or cw.course.short_name

    def find(self, course: Course | None) -> CourseWeek | None:
        return next((cw for cw in self.weeks if course is not None and cw.course.id == course.id), None)

    def holds(self, course: Course | None) -> bool:
        """The "No course" group (no Courses) holds what has no Course."""
        return course is None if not self.weeks else self.find(course) is not None

    def prefix(self, course: Course | None) -> str:
        """The Course's tag before a line, when the Offering has more than one Course."""
        cw = self.find(course)
        return f"{self.tag(cw)} " if cw is not None and len(self.weeks) > 1 else ""

    @property
    def all_word(self) -> str:
        return "both" if len(self.weeks) == 2 else "all"

    @property
    def checked(self) -> list[CourseWeek]:
        return [cw for cw in self.weeks if not cw.error]

    def who(self, weeks: Sequence[CourseWeek]) -> str:
        """Which of the Offering's Courses a line is about, as a suffix."""
        if len(self.weeks) == 1:
            return ""
        if len(weeks) == len(self.weeks):
            return f" ({self.all_word})"
        return ": " + ", ".join(self.tag(cw) for cw in weeks)

    def merged(self, values: dict[int, str], counts: bool = False) -> str:
        """One value for the Offering: alone for a single Course; marked "both"
        (or "all"), or "each" for counts, when every Course has the same one;
        else each Course's own."""
        if len(self.weeks) == 1:
            return next(iter(values.values()))
        distinct = set(values.values())
        if len(values) == len(self.weeks) and len(distinct) == 1:
            return f"{distinct.pop()} ({'each' if counts else self.all_word})"
        return "; ".join(f"{self.tag(cw)} {values[cw.course.id]}" for cw in self.weeks if cw.course.id in values)


def _groups(weeks: Sequence[CourseWeek]) -> list[_Group]:
    groups: dict[tuple[str | None, str | None, str | None], _Group] = {}
    for cw in weeks:
        c = cw.course
        key = offering_key(c)
        groups.setdefault(key, _Group(c.offering or c.short_name, [])).weeks.append(cw)
    found = list(groups.values())
    for g in found:
        same = [o for o in found if o.label == g.label]
        if len(same) > 1:
            c = g.weeks[0].course
            terms = {o.weeks[0].course.term for o in same}
            extra = [c.term or ""] if len(terms) > 1 else []
            extra += [c.part_of_term or ""] if len(same) > len(terms) else []
            g.label = f"{g.label} ({', '.join(e for e in extra if e)})"
    return found


def _by_title(
    group: _Group, keep: Callable[[Work], bool], value: Callable[[Work], str | None], counts: bool = False
) -> list[tuple[datetime | None, str, str]]:
    """(earliest due, title, merged value) for each title kept in any Course, by due date."""
    found: dict[str, dict[int, str]] = {}
    first_due: dict[str, datetime | None] = {}
    for cw in group.weeks:
        for w in cw.work:
            if not keep(w):
                continue
            v = value(w)
            if v is None:
                continue
            found.setdefault(w.title, {})[cw.course.id] = v
            old = first_due.get(w.title)
            if w.title not in first_due or (w.due and (old is None or w.due < old)):
                first_due[w.title] = w.due
    far = datetime.max.replace(tzinfo=EASTERN)
    rows = [(first_due[t], t, group.merged(v, counts)) for t, v in found.items()]
    return sorted(rows, key=lambda r: (r[0] or far, r[1]))


# --- Sections ---


def _minute(moment: datetime | None) -> datetime | None:
    return moment.replace(second=0, microsecond=0) if moment else None


def _out_of_step(group: _Group) -> list[str]:
    """Titles not in every Course of the Offering, and due dates that differ, across the term."""
    checked = group.checked
    if len(checked) < 2:
        return []
    dues: dict[str, dict[int, datetime | None]] = {}
    for cw in checked:
        for w in cw.work:
            dues.setdefault(w.title, {})[cw.course.id] = w.due
    far = datetime.max.replace(tzinfo=EASTERN)
    rows: list[tuple[datetime, str, str]] = []
    for title, by_course in dues.items():
        first = min((d for d in by_course.values() if d), default=far)
        if len(by_course) < len(checked):
            tags = ", ".join(group.tag(cw) for cw in checked if cw.course.id in by_course)
            rows.append((first, title, f"- {title} is only in {tags}"))
        elif len({_minute(d) for d in by_course.values()}) > 1:
            each = "; ".join(f"{group.tag(cw)} {when(d) if (d := by_course[cw.course.id]) else 'no due date'}" for cw in checked)
            rows.append((first, title, f"- {title} due dates differ: {each}"))
    return [line for *_key, line in sorted(rows)]


def _span(start: datetime) -> str:
    first, last = start.astimezone(EASTERN), (start + timedelta(days=6)).astimezone(EASTERN)
    return f"{first:%a %b} {first.day} to {last:%a %b} {last.day}"


def gaps(group_weeks: Sequence[CourseWeek], week: WeekAhead) -> list[tuple[str, datetime, list[CourseWeek]]]:
    """("this week" | "next week", its Monday, Courses with no announcement posting that week).
    A Course with nothing due by the end of the week after hasn't started, and
    one with nothing due from that week on has ended, so neither has a gap."""
    found = []
    for name, start in (("this week", week.start), ("next week", week.end)):
        end = week_bounds(start.astimezone(EASTERN).date())[1]

        def running(cw: CourseWeek) -> bool:
            dues = [w.due for w in cw.work if w.due is not None]
            return any(d < end + WEEK for d in dues) and any(d >= start for d in dues)

        quiet = [cw for cw in group_weeks
                 if not cw.error and running(cw) and not any(start <= a.when < end for a in cw.announcements)]
        if quiet:
            found.append((name, start, quiet))
    return found


def _needs_a_fix(group: _Group, week: WeekAhead) -> list[str]:
    lines = [f"- {group.tag(cw)} was not checked: {cw.error}" for cw in group.weeks if cw.error]

    def hidden_this_week(w: Work) -> bool:
        return bool(w.hidden) and w.due is not None and week.start <= w.due < week.end

    lines += [f"- {title} (due {when(due)}) is hidden from students: {v}"
              for due, title, v in _by_title(group, hidden_this_week, lambda w: w.hidden) if due]
    lines += _out_of_step(group)
    lines += [f"- No announcement posts {name}, {_span(start)}{group.who(quiet)}" for name, start, quiet in gaps(group.weeks, week)]
    return lines



def _due_this_week(group: _Group, week: WeekAhead) -> list[str]:
    def in_week(w: Work) -> bool:
        return w.due is not None and week.start <= w.due < week.end

    def value(w: Work) -> str:
        assert w.due is not None
        return when(w.due) + (", passed" if w.due < week.now else "")

    return [f"- {title}: {v}" for _due, title, v in _by_title(group, in_week, value)]


def _backlog(group: _Group, week: WeekAhead) -> list[str]:
    def waiting(w: Work) -> bool:
        return w.due is not None and w.due < week.now and (w.needs_grading > 0 or w.unreleased > 0)

    def counts(w: Work) -> str:
        parts = [f"{w.needs_grading} to grade"] if w.needs_grading else []
        return ", ".join(parts + ([f"{w.unreleased} not released"] if w.unreleased else []))

    lines = []
    for due, title, v in _by_title(group, waiting, counts, counts=True):
        assert due is not None
        lines.append(f"- {title}, due {when(due)} ({(week.now - due).days} days ago): {v}")
    return lines


def _announcements(group: _Group, week: WeekAhead) -> list[str]:
    found: dict[str, dict[int, str]] = {}
    first: dict[str, datetime] = {}
    for cw in group.weeks:
        for a in cw.announcements:
            if week.start <= a.when < week.end:
                found.setdefault(a.title, {})[cw.course.id] = when(a.when) + (", posted" if a.when <= week.now else "")
                first[a.title] = min(first.get(a.title, a.when), a.when)
    return [f"- {t}: {group.merged(found[t])}" for t in sorted(found, key=lambda t: (first[t], t))]


def _peer_reviews(group: _Group, week: WeekAhead) -> list[str]:
    def owed(w: Work) -> bool:
        return w.peer_reviews is not None and w.peer_reviews[0] > 0 and w.due is not None \
            and week.start - WEEK <= w.due < week.end

    def value(w: Work) -> str:
        assert w.peer_reviews is not None
        return f"{w.peer_reviews[0]} of {w.peer_reviews[1]} not done"

    return [f"- {title}, due {when(due)}: {v}" for due, title, v in _by_title(group, owed, value, counts=True) if due]


MISSING_FLAG = 2  # missing this many this term gets a student named


def _missing(group: _Group, week: WeekAhead) -> list[str]:
    def last_week(w: Work) -> bool:
        return bool(w.missing) and w.due is not None and week.start - WEEK <= w.due < week.start

    lines = [f"- {title}, due {when(due)}: {v}"
             for due, title, v in _by_title(group, last_week, lambda w: f"{len(w.missing)} missing", counts=True) if due]
    named: dict[int, str] = {}
    for cw in group.checked:
        counts: dict[Student, int] = {}
        for w in cw.work:
            if w.due is not None and w.due < week.now:
                for s in w.missing:
                    counts[s] = counts.get(s, 0) + 1
        flagged = sorted((s for s, n in counts.items() if n >= MISSING_FLAG), key=lambda s: (-counts[s], s.sortable_name))
        if flagged:
            named[cw.course.id] = ", ".join(f"{s.name} ({counts[s]})" for s in flagged)
    if named:
        each = "; ".join(f"{group.tag(cw)} {named[cw.course.id]}" for cw in group.weeks if cw.course.id in named) \
            if len(group.weeks) > 1 else next(iter(named.values()))
        lines.append(f"- Missing {MISSING_FLAG} or more this term: {each}")
    return lines


def _first_line(text: str) -> str:
    return text.strip().splitlines()[0] if text.strip() else ""


def _still_open(group: _Group, week: WeekAhead) -> list[str]:
    lines: list[str] = []
    for cw in group.weeks:
        for i in sorted(cw.unanswered, key=lambda i: i.when):
            lines += [f"- {group.prefix(cw.course)}{i.who}, {i.note}: {_first_line(i.body)} (clear id: {i.entry_id})", f"  {i.url}"]
    for u in sorted((u for u in week.unread if group.holds(u.course)), key=lambda u: u.last):
        prefix = group.prefix(u.course)
        lead = f"{prefix}unread" if prefix else "Unread"
        lines += [f"- {lead} message from {u.who}, {when(u.last)}: {u.subject}", f"  {u.url}"]
    return lines


def _day(day: date) -> str:
    return f"{day:%a %b} {day.day}"


def _todos(group: _Group, week: WeekAhead) -> list[str]:
    first, last = week.start.astimezone(EASTERN).date(), week.end.astimezone(EASTERN).date()
    rows: list[tuple[int, date, str]] = []
    for notes in group_todos([t for t in week.todos if group.holds(t.course)]):
        t, done = notes[0], all(n.done for n in notes)
        weeks = [cw for cw in group.weeks if any(n.course and n.course.id == cw.course.id for n in notes)]
        text = f"{t.title}{group.who(weeks) if weeks else ''}{', done' if done else ''} [id {t.id}]"
        if t.day is None:
            if not done:
                rows.append((2, date.max, f"- No date: {text}"))
        elif first <= t.day < last:
            rows.append((0, t.day, f"- {_day(t.day)}: {text}"))
        elif t.day < first and not done:
            rows.append((1, t.day, f"- Overdue, {_day(t.day)}: {text}"))
    return [line for *_key, line in sorted(rows)]


SECTIONS: list[tuple[str, Callable[[_Group, WeekAhead], list[str]]]] = [
    ("Needs a fix", _needs_a_fix),
    ("Grading backlog", _backlog),
    ("Due this week", _due_this_week),
    ("Announcements posting", _announcements),
    ("Peer reviews owed", _peer_reviews),
    ("Missing work last week", _missing),
    ("Still open", _still_open),
    ("To-dos", _todos),
]


def build_week(
    weeks: Sequence[CourseWeek], todos: Sequence[Todo], unread: Sequence[Unread], start: datetime, now: datetime
) -> WeekAhead:
    """The Week ahead starting ``start`` (a Monday, 00:00 Eastern), as of ``now``.
    To-dos for Courses outside the run are left out."""
    end = week_bounds(start.astimezone(EASTERN).date())[1]
    ids = {cw.course.id for cw in weeks}
    week = WeekAhead(start, end, now, [cw.course for cw in weeks],
                     [t for t in todos if t.course is None or t.course.id in ids], list(unread))
    groups = [*_groups(weeks), _Group("No course", [])]
    week.gaps = [(cw.course, name, gap_start) for g in groups for name, gap_start, quiet in gaps(g.weeks, week) for cw in quiet]
    for heading, lines_for in SECTIONS:
        found = [(g.label, lines) for g in groups if (lines := lines_for(g, week))]
        week.sections.append((heading, found))
    return week


# --- Rendering ---


def render_markdown(week: WeekAhead) -> str:
    last_day = (week.end - timedelta(days=1)).astimezone(EASTERN)
    first = week.start.astimezone(EASTERN)
    labels = course_labels(week.courses)
    names = ", ".join(labels[c.id] for c in week.courses) or "none"
    out = [f"# Week ahead, {first:%a %b} {first.day} to {last_day:%a %b} {last_day.day}, {last_day.year}", "",
           f"Run {stamp(week.now)}. Courses: {names}.", ""]
    for heading, groups in week.sections:
        out += [f"## {heading}", ""]
        if not groups:
            out += ["Nothing this week.", ""]
        for label, lines in groups:
            out += [f"### {label}", "", *lines, ""]
    return "\n".join(out).rstrip() + "\n"


def report_name(start: datetime, partial: bool) -> str:
    monday = start.astimezone(EASTERN).date().isoformat()
    return f"{monday}-partial.md" if partial else f"{monday}.md"


def render_json(week: WeekAhead, report: str | None, local: Path | None, partial: bool) -> str:
    gap_list = [
        {"course": course.qualified_name, "week": name, "week_start": start.astimezone(EASTERN).date().isoformat()}
        for course, name, start in week.gaps
    ]
    return json.dumps({
        "report": report,
        "local": str(local) if local else None,
        "partial": partial,
        "week_start": week.start.astimezone(EASTERN).date().isoformat(),
        "week_end": (week.end - timedelta(days=1)).astimezone(EASTERN).date().isoformat(),
        "now": week.now.isoformat(),
        "courses": [c.qualified_name for c in week.courses],
        "sections": {heading: [{"group": label, "lines": lines} for label, lines in groups] for heading, groups in week.sections},
        "gaps": gap_list,
        "markdown": render_markdown(week),
    }, indent=2)
