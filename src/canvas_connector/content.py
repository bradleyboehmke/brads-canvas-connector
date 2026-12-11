"""Content push: copy pages from a Course repo into Courses as Drafts,
matched to the existing item by title, and Release them (ADR 0002).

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
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from canvas_connector.client import CanvasClient, CanvasNotFound
from canvas_connector.courses import Course
from canvas_connector.markup import ImageSource, local_images, read_source, to_html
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
class Content:
    """A page from a Course repo, ready to render for any Course."""

    title: str
    markdown: str
    images: dict[str, LocalImage]  # each local image, as written in the file

    @classmethod
    def read(cls, path: Path) -> Content:
        source = read_source(path.read_text(encoding="utf-8"), path.name)
        images: dict[str, LocalImage] = {}
        missing = []
        for src in local_images(source.body):
            image = path.parent / src
            if image.is_file():
                images[src] = LocalImage(image, fingerprint_bytes(image.read_bytes()))
            else:
                missing.append(src)
        if missing:
            raise ValueError(f"{path.name} points to images that aren't there: {', '.join(missing)}")
        return cls(source.title, source.body, images)

    def html(self, image_source: ImageSource | None = None) -> str:
        """The page as HTML. Without ``image_source``, each local image is
        named by its fingerprint, so the HTML changes exactly when an image does."""
        return to_html(self.markdown, image_source or (lambda src: f"sha256:{self.images[src].fingerprint}"))


@dataclass(frozen=True)
class PlannedPush:
    """What a Push will do in one Course."""

    course: Course
    content: Content
    existing: dict[str, Any] | None  # the Canvas page with the same title, with its body
    last: Pushed | None  # what the last Push left there
    renaming: str | None = None  # the existing page's old title, when it is being renamed

    @property
    def title(self) -> str:
        return self.content.title

    @property
    def html(self) -> str:
        return self.content.html()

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
        if self.existing.get("body") != self.last.canvas:
            return "edited"
        if self.renaming is None and self.last.sent == fingerprint(self.html):
            return "unchanged"
        return "update"

    @property
    def differences(self) -> str:
        """For an edited item, what changed in Canvas; for an unknown one, Canvas against the repo."""
        canvas = str((self.existing or {}).get("body") or "")
        before, after = (self.last.canvas, canvas) if self.last else (canvas, self.html)
        return "\n".join(
            line.rstrip("\n")
            for line in difflib.unified_diff(_lines(before), _lines(after), "before", "after", lineterm="")
        )


def plan_push(
    client: CanvasClient, courses: Sequence[Course], path: Path, root: Path, rename_from: str | None = None
) -> list[PlannedPush]:
    """What pushing the file would do in each Course. With ``rename_from``, the
    page with that old title is renamed instead of a second page being made."""
    content = Content.read(path)
    planned = []
    for course in courses:
        existing = _find_page(client, course, content.title)
        renaming = None
        if rename_from is not None and rename_from != content.title:
            old = _find_page(client, course, rename_from)
            if old is not None and existing is not None:
                raise LookupError(
                    f"{course.qualified_name} has pages titled both '{rename_from}' and '{content.title}'. "
                    f"Delete one in Canvas before renaming."
                )
            if old is None and existing is None:
                raise LookupError(f"{course.qualified_name} has no page titled '{rename_from}' to rename.")
            if old is not None:
                existing, renaming = old, rename_from
        last = PushRecord.load(root, course).items.get(_key(existing)) if existing else None
        planned.append(PlannedPush(course, content, existing, last, renaming))
    return planned


def send_push(client: CanvasClient, planned: PlannedPush, root: Path) -> None:
    """Create or update the page as the plan says, and record what was sent."""
    course = planned.course
    record = PushRecord.load(root, course)
    html = planned.content.html(_upload_images(client, course, planned.content, record))
    pages = f"/courses/{course.id}/pages"
    if planned.existing is None:
        page = client.post(pages, {"wiki_page": {"title": planned.title, "body": html, "published": False}})
    else:
        page = client.put(f"{pages}/{planned.existing['url']}", {"wiki_page": {"title": planned.title, "body": html}})
    record.items[_key(page)] = Pushed(fingerprint(planned.html), str(page.get("body") or ""))
    record.save()


IMAGE_FOLDER = "connector-images"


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


def _find_page(client: CanvasClient, course: Course, title: str) -> dict[str, Any] | None:
    matches = [p for p in client.get_all(f"/courses/{course.id}/pages", {"search_term": title}) if p.get("title") == title]
    if not matches:
        return None
    if len(matches) > 1:
        raise LookupError(f"{course.qualified_name} has {len(matches)} pages titled '{title}'. Delete or rename the extras in Canvas.")
    return dict(client.get(f"/courses/{course.id}/pages/{matches[0]['url']}"))


def _key(page: dict[str, Any]) -> str:
    return f"page:{page['page_id']}"


_BLOCK_END = re.compile(r"(</(?:p|h[1-6]|li|ul|ol|tr|table|thead|tbody|div|pre|blockquote)>)")


def _lines(html: str) -> list[str]:
    """HTML split after each block, so a difference shows the blocks that changed."""
    return [line for line in _BLOCK_END.sub(r"\1\n", html).splitlines() if line.strip()]
