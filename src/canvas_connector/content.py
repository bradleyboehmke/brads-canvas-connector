"""Content push: copy pages and quizzes from a Course repo into Courses as
Drafts, matched to the existing item by title, and Release them (ADR 0002).

A push record for each Course, kept in the data folder outside every repo,
holds what was last pushed, so a Push can tell when the Canvas copy was
edited since and stop instead of overwriting the edit.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import mimetypes
import re
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from canvas_connector.client import CanvasClient, CanvasNotFound
from canvas_connector.courses import Course
from canvas_connector.markup import ImageSource, local_images, read_source, to_html
from canvas_connector.quizzes import Quiz, answer_key_path, is_quiz, read_quiz
from canvas_connector.submissions import course_folder


@dataclass(frozen=True)
class Pushed:
    """What the last Push sent, and the Canvas copy it left behind."""

    sent: str  # fingerprint of what the connector sent
    canvas: str  # the item as Canvas stored it


class PushRecord:
    """What the connector last pushed into one Course."""

    def __init__(self, path: Path, items: dict[str, Pushed], images: dict[str, str]) -> None:
        self.path = path
        self.items = items
        self.images = images  # an uploaded image's fingerprint -> where it lives in Canvas

    @classmethod
    def load(cls, root: Path, course: Course) -> PushRecord:
        path = course_folder(root, course) / "pushed.json"
        if not path.exists():
            return cls(path, {}, {})
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(path, {key: Pushed(**item) for key, item in raw.get("items", {}).items()}, dict(raw.get("images", {})))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        items = {key: {"sent": p.sent, "canvas": p.canvas} for key, p in self.items.items()}
        self.path.write_text(json.dumps({"items": items, "images": self.images}, indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class LocalImage:
    path: Path
    fingerprint: str


@dataclass(frozen=True)
class Content(ABC):
    """A page or quiz from a Course repo, ready for any Course, and how its
    kind of item is found, read and written in Canvas."""

    noun: ClassVar[str]
    title: str
    images: dict[str, LocalImage]  # each local image, as written in the file

    def text(self, image_source: ImageSource | None = None) -> str:
        """The item as it would be sent, as comparable text. Without
        ``image_source``, each local image is named by its fingerprint, so the
        text changes exactly when an image does."""
        return self._text(image_source or (lambda src: f"sha256:{self.images[src].fingerprint}"))

    @abstractmethod
    def _text(self, image_source: ImageSource) -> str: ...

    @abstractmethod
    def find(self, client: CanvasClient, course: Course, title: str) -> dict[str, Any] | None:
        """The Course's item with this title, if any."""

    @abstractmethod
    def canvas_text(self, client: CanvasClient, course: Course, item: dict[str, Any]) -> str:
        """The item as Canvas holds it, comparable with what the last Push left."""

    @abstractmethod
    def create(self, client: CanvasClient, course: Course, image_source: ImageSource) -> dict[str, Any]: ...

    @abstractmethod
    def update(self, client: CanvasClient, course: Course, item: dict[str, Any], image_source: ImageSource) -> dict[str, Any]: ...

    @abstractmethod
    def release(self, client: CanvasClient, course: Course, item: dict[str, Any]) -> None: ...

    @staticmethod
    @abstractmethod
    def key(item: dict[str, Any]) -> str:
        """The item's entry in the push record."""


@dataclass(frozen=True)
class Page(Content):
    noun: ClassVar[str] = "page"
    markdown: str = ""

    def _text(self, image_source: ImageSource) -> str:
        return to_html(self.markdown, image_source)

    def find(self, client: CanvasClient, course: Course, title: str) -> dict[str, Any] | None:
        found = _one_titled(client.get_all(f"/courses/{course.id}/pages", {"search_term": title}), title, "pages", course)
        return None if found is None else dict(client.get(f"/courses/{course.id}/pages/{found['url']}"))

    def canvas_text(self, client: CanvasClient, course: Course, item: dict[str, Any]) -> str:
        return str(item.get("body") or "")

    def create(self, client: CanvasClient, course: Course, image_source: ImageSource) -> dict[str, Any]:
        body = {"title": self.title, "body": self.text(image_source), "published": False}
        return dict(client.post(f"/courses/{course.id}/pages", {"wiki_page": body}))

    def update(self, client: CanvasClient, course: Course, item: dict[str, Any], image_source: ImageSource) -> dict[str, Any]:
        body = {"title": self.title, "body": self.text(image_source)}
        return dict(client.put(f"/courses/{course.id}/pages/{item['url']}", {"wiki_page": body}))

    def release(self, client: CanvasClient, course: Course, item: dict[str, Any]) -> None:
        client.put(f"/courses/{course.id}/pages/{item['url']}", {"wiki_page": {"published": True}})

    @staticmethod
    def key(item: dict[str, Any]) -> str:
        return f"page:{item['page_id']}"


@dataclass(frozen=True)
class QuizContent(Content):
    noun: ClassVar[str] = "quiz"
    quiz: Quiz | None = None

    @property
    def _quiz(self) -> Quiz:
        assert self.quiz is not None
        return self.quiz

    def _payload(self, image_source: ImageSource) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        return self._quiz.settings(image_source), [q.payload(image_source) for q in self._quiz.questions]

    def _text(self, image_source: ImageSource) -> str:
        return _quiz_summary(*self._payload(image_source))

    def find(self, client: CanvasClient, course: Course, title: str) -> dict[str, Any] | None:
        return _one_titled(client.get_all(f"/courses/{course.id}/quizzes", {"search_term": title}), title, "quizzes", course)

    def canvas_text(self, client: CanvasClient, course: Course, item: dict[str, Any]) -> str:
        path = f"/courses/{course.id}/quizzes/{item['id']}"
        return _quiz_summary(client.get(path), client.get_all(f"{path}/questions"))

    def create(self, client: CanvasClient, course: Course, image_source: ImageSource) -> dict[str, Any]:
        settings, questions = self._payload(image_source)
        quiz = dict(client.post(f"/courses/{course.id}/quizzes", {"quiz": {**settings, "published": False}}))
        return self._replace_questions(client, course, quiz, settings, questions)

    def update(self, client: CanvasClient, course: Course, item: dict[str, Any], image_source: ImageSource) -> dict[str, Any]:
        """Replace the quiz's settings and every question."""
        settings, questions = self._payload(image_source)
        return self._replace_questions(client, course, item, settings, questions)

    def _replace_questions(
        self, client: CanvasClient, course: Course, quiz: dict[str, Any], settings: dict[str, Any], questions: list[dict[str, Any]]
    ) -> dict[str, Any]:
        path = f"/courses/{course.id}/quizzes/{quiz['id']}"
        for old in client.get_all(f"{path}/questions"):
            client.delete(f"{path}/questions/{old['id']}")
        for position, question in enumerate(questions, start=1):
            client.post(f"{path}/questions", {"question": {**question, "position": position}})
        # Saved after its questions, since Canvas totals a quiz's points only when it is saved.
        return dict(client.put(path, {"quiz": settings}))

    def release(self, client: CanvasClient, course: Course, item: dict[str, Any]) -> None:
        client.put(f"/courses/{course.id}/quizzes/{item['id']}", {"quiz": {"published": True}})

    @staticmethod
    def key(item: dict[str, Any]) -> str:
        return f"quiz:{item['id']}"


def read_content(path: Path, key: Path | None = None) -> Content:
    """A page, or a quiz merged with its Answer key (``key``, or its usual place)."""
    text = path.read_text(encoding="utf-8")
    if not is_quiz(text):
        if key is not None:
            raise ValueError(f"{path.name} is a page, not a quiz, so it takes no Answer key.")
        source = read_source(text, path.name)
        return Page(source.title, _images(path, source.body), source.body)
    key = key or answer_key_path(path)
    if not key.is_file():
        raise LookupError(f"No Answer key for {path.name} at {key}. Write it there, or give it with --key.")
    quiz = read_quiz(text, path.name, key.read_text(encoding="utf-8"))
    return QuizContent(quiz.title, _images(path, text), quiz)


@dataclass(frozen=True)
class PlannedPush:
    """What a Push will do in one Course."""

    course: Course
    content: Content
    existing: dict[str, Any] | None  # the Course's item with the same title
    canvas: str | None  # that item as Canvas holds it
    last: Pushed | None  # what the last Push left there
    renaming: str | None = None  # the existing item's old title, when it is being renamed

    @property
    def title(self) -> str:
        return self.content.title

    @property
    def released(self) -> bool:
        return bool(self.existing and self.existing.get("published"))

    @property
    def action(self) -> str:
        """create, update, unchanged, edited (in Canvas since the last Push) or unknown (never pushed from here)."""
        if self.existing is None:
            return "create"
        if self.last is None:
            return "unknown"
        if self.canvas != self.last.canvas:
            return "edited"
        if self.renaming is None and self.last.sent == fingerprint(self.content.text()):
            return "unchanged"
        return "update"

    @property
    def differences(self) -> str:
        """For an edited item, what changed in Canvas; for an unknown one, Canvas against the repo."""
        canvas = self.canvas or ""
        before, after = (self.last.canvas, canvas) if self.last else (canvas, self.content.text())
        return "\n".join(difflib.unified_diff(_lines(before), _lines(after), "before", "after", lineterm=""))


def plan_push(
    client: CanvasClient,
    courses: Sequence[Course],
    path: Path,
    root: Path,
    rename_from: str | None = None,
    key: Path | None = None,
) -> list[PlannedPush]:
    """What pushing the file would do in each Course. With ``rename_from``, the
    item with that old title is renamed instead of a second one being made."""
    content = read_content(path, key)
    planned = []
    for course in courses:
        existing = content.find(client, course, content.title)
        renaming = None
        if rename_from is not None and rename_from != content.title:
            old = content.find(client, course, rename_from)
            if old is not None and existing is not None:
                raise LookupError(
                    f"{course.qualified_name} has {content.noun}s titled both '{rename_from}' and '{content.title}'. "
                    f"Delete one in Canvas before renaming."
                )
            if old is None and existing is None:
                raise LookupError(f"{course.qualified_name} has no {content.noun} titled '{rename_from}' to rename.")
            if old is not None:
                existing, renaming = old, rename_from
        canvas = content.canvas_text(client, course, existing) if existing else None
        last = PushRecord.load(root, course).items.get(content.key(existing)) if existing else None
        plan = PlannedPush(course, content, existing, canvas, last, renaming)
        if isinstance(content, QuizContent) and plan.released and plan.action != "unchanged":
            raise ValueError(
                f"'{plan.title}' in {course.qualified_name} is a Released quiz, so nothing was pushed. "
                f"Unpublish it in Canvas first; changing a quiz students can take breaks their attempts."
            )
        planned.append(plan)
    return planned


def send_push(client: CanvasClient, planned: PlannedPush, root: Path) -> None:
    """Create or update the item as the plan says, and record what was sent."""
    course, content = planned.course, planned.content
    record = PushRecord.load(root, course)
    image_source = _upload_images(client, course, content, record)
    if planned.existing is None:
        item = content.create(client, course, image_source)
    else:
        item = content.update(client, course, planned.existing, image_source)
    record.items[content.key(item)] = Pushed(fingerprint(content.text()), content.canvas_text(client, course, item))
    record.save()


@dataclass(frozen=True)
class PlannedRelease:
    """A pushed item in one Course, to be Released."""

    course: Course
    content: Content
    item: dict[str, Any]

    @property
    def released(self) -> bool:
        return bool(self.item.get("published"))


def plan_release(client: CanvasClient, courses: Sequence[Course], path: Path) -> list[PlannedRelease]:
    """The item pushed from the file in each Course. Releasing needs only its
    title, so a quiz's Answer key isn't read."""
    text = path.read_text(encoding="utf-8")
    title = read_source(text, path.name).title
    content: Content = QuizContent(title, {}) if is_quiz(text) else Page(title, {})
    planned = []
    for course in courses:
        item = content.find(client, course, title)
        if item is None:
            raise LookupError(f"{course.qualified_name} has no {content.noun} titled '{title}'. Push it first.")
        planned.append(PlannedRelease(course, content, item))
    return planned


def send_release(client: CanvasClient, planned: PlannedRelease) -> None:
    """Make the item visible to students. A Release: confirm first."""
    planned.content.release(client, planned.course, planned.item)


IMAGE_FOLDER = "connector-images"


def _images(path: Path, markdown: str) -> dict[str, LocalImage]:
    images: dict[str, LocalImage] = {}
    missing = []
    for src in local_images(markdown):
        image = path.parent / src
        if image.is_file():
            images[src] = LocalImage(image, fingerprint_bytes(image.read_bytes()))
        else:
            missing.append(src)
    if missing:
        raise ValueError(f"{path.name} points to images that aren't there: {', '.join(missing)}")
    return images


def _upload_images(client: CanvasClient, course: Course, content: Content, record: PushRecord) -> ImageSource:
    """Upload each local image Canvas doesn't have yet into a hidden folder in
    the Course's files, and say where each one lives."""
    folder_id: int | None = None
    for image in content.images.values():
        if image.fingerprint in record.images:
            continue
        if folder_id is None:
            folder_id = _image_folder(client, course)
        content_type = mimetypes.guess_type(image.path.name)[0] or "application/octet-stream"
        uploaded = client.upload_file(
            f"/courses/{course.id}/files", image.path.name, image.path.read_bytes(), content_type, folder_id
        )
        record.images[image.fingerprint] = f"/courses/{course.id}/files/{uploaded['id']}/preview"
        record.save()
    return lambda src: record.images[content.images[src].fingerprint]


def _image_folder(client: CanvasClient, course: Course) -> int:
    """The Course's hidden folder for pushed images: students can open its
    files from a page but don't see it listed."""
    try:
        return int(client.get(f"/courses/{course.id}/folders/by_path/{IMAGE_FOLDER}")[-1]["id"])
    except CanvasNotFound:
        created = client.post(f"/courses/{course.id}/folders", {"name": IMAGE_FOLDER, "parent_folder_path": "/", "hidden": True})
        return int(created["id"])


def fingerprint(text: str) -> str:
    return fingerprint_bytes(text.encode("utf-8"))


def fingerprint_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _one_titled(items: list[Any], title: str, nouns: str, course: Course) -> dict[str, Any] | None:
    matches = [dict(i) for i in items if i.get("title") == title]
    if len(matches) > 1:
        raise LookupError(f"{course.qualified_name} has {len(matches)} {nouns} titled '{title}'. Delete or rename the extras in Canvas.")
    return matches[0] if matches else None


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


def _quiz_summary(settings: dict[str, Any], questions: list[dict[str, Any]]) -> str:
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


_BLOCK_END = re.compile(r"(</(?:p|h[1-6]|li|ul|ol|tr|table|thead|tbody|div|pre|blockquote)>)")


def _lines(text: str) -> list[str]:
    """Text split after each HTML block, so a difference shows the blocks that changed."""
    return [line for line in _BLOCK_END.sub(r"\1\n", text).splitlines() if line.strip()]
