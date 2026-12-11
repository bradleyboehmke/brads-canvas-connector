"""Pushing pages from a Course repo into Canvas as Drafts, and Releasing them,
run end to end against a fake Canvas, a real Course repo folder and a real
data folder for the push record."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from click.testing import CliRunner, Result

from canvas_connector.cli import cli
from fake_canvas import FakeCanvas, saved

NOW = datetime(2026, 12, 11, 14, 30, tzinfo=ZoneInfo("America/New_York"))


class FakePages:
    """Canvas's pages in one Course, created and updated as the connector asks."""

    def __init__(self, fake: FakeCanvas, course_id: int) -> None:
        self.fake = fake
        self.base = f"/courses/{course_id}/pages"
        self.pages: dict[str, dict[str, Any]] = {}
        self.next_id = 8001
        fake.routes[f"GET {self.base}"] = lambda request: httpx.Response(
            200, json=[{k: v for k, v in p.items() if k != "body"} for p in self.pages.values()]
        )
        fake.routes[f"POST {self.base}"] = self.create

    def add(self, title: str, body: str, published: bool = False) -> dict[str, Any]:
        url = title.lower().replace(" ", "-").replace(":", "")
        page = {"page_id": self.next_id, "url": url, "title": title, "body": body, "published": published}
        self.next_id += 1
        self.pages[url] = page
        self.fake.routes[f"GET {self.base}/{url}"] = lambda request: httpx.Response(200, json=self.pages[url])
        self.fake.routes[f"PUT {self.base}/{url}"] = self.update
        return page

    def create(self, request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)["wiki_page"]
        return httpx.Response(200, json=self.add(sent["title"], sent["body"], sent.get("published", False)))

    def update(self, request: httpx.Request) -> httpx.Response:
        url = request.url.path.rsplit("/", 1)[1]
        self.pages[url].update(json.loads(request.content)["wiki_page"])
        return httpx.Response(200, json=self.pages[url])


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A Course repo: a git working tree."""
    folder = tmp_path / "uc-bana-4080"
    (folder / ".git").mkdir(parents=True)
    (folder / "book").mkdir()
    return folder


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "canvas-data"


@pytest.fixture
def fake() -> FakeCanvas:
    return FakeCanvas({"/courses": saved("courses"), "/courses/101": saved("course_101"), "/courses/102": saved("course_102")})


def run(fake: FakeCanvas, data_dir: Path, *args: str, answer: str | None = None) -> Result:
    return CliRunner().invoke(
        cli,
        list(args),
        obj={"client": fake.client(), "now": NOW},
        env={"CANVAS_DATA_DIR": str(data_dir)},
        input=answer,
    )


def writes(fake: FakeCanvas) -> list[tuple[str, str, Any]]:
    return [
        (r.method, r.url.path.removeprefix("/api/v1"), json.loads(r.content) if r.headers.get("content-type") == "application/json" else None)
        for r in fake.writes()
    ]


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_push_creates_a_new_page_as_a_draft_titled_by_its_heading(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    page = write(repo / "book" / "module-06-overview.qmd", "# Module 6: Creating Efficient Code {.unnumbered}\n\nWrite **clean** code.\n")
    FakePages(fake, 101)

    result = run(fake, data_dir, "push", "bana4080-001", str(page))

    assert result.exit_code == 0, result.output
    assert writes(fake) == [
        (
            "POST",
            "/courses/101/pages",
            {
                "wiki_page": {
                    "title": "Module 6: Creating Efficient Code",
                    "body": "<p>Write <strong>clean</strong> code.</p>\n",
                    "published": False,
                }
            },
        )
    ]
    assert "Created Draft page 'Module 6: Creating Efficient Code' in bana4080-001-full" in result.output


def test_pushing_again_updates_the_page_with_the_same_title(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    pages = FakePages(fake, 101)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nFirst version.\n")
    run(fake, data_dir, "push", "bana4080-001", str(page))
    write(page, "# Week 6\n\nSecond version.\n")
    fake.requests.clear()

    result = run(fake, data_dir, "push", "bana4080-001", str(page))

    assert result.exit_code == 0, result.output
    assert writes(fake) == [("PUT", "/courses/101/pages/week-6", {"wiki_page": {"title": "Week 6", "body": "<p>Second version.</p>\n"}})]
    assert list(pages.pages) == ["week-6"]
    assert "Updated Draft page 'Week 6' in bana4080-001-full" in result.output


def test_pushing_an_unchanged_page_sends_nothing(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    FakePages(fake, 101)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nSame text.\n")
    run(fake, data_dir, "push", "bana4080-001", str(page))
    fake.requests.clear()

    result = run(fake, data_dir, "push", "bana4080-001", str(page))

    assert result.exit_code == 0, result.output
    assert writes(fake) == []
    assert "'Week 6' in bana4080-001-full is unchanged" in result.output


def test_push_stops_and_shows_the_differences_when_the_page_was_edited_in_canvas(
    fake: FakeCanvas, repo: Path, data_dir: Path
) -> None:
    pages = FakePages(fake, 101)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nRead chapter 16.\n")
    run(fake, data_dir, "push", "bana4080-001", str(page))
    pages.pages["week-6"]["body"] = "<p>Read chapter 16 and 17.</p>"
    write(page, "# Week 6\n\nRead chapter 18.\n")
    fake.requests.clear()

    result = run(fake, data_dir, "push", "bana4080-001", str(page))

    assert result.exit_code != 0
    assert writes(fake) == []
    assert "'Week 6' in bana4080-001-full was edited in Canvas since your last Push" in result.output
    assert "-<p>Read chapter 16.</p>" in result.output
    assert "+<p>Read chapter 16 and 17.</p>" in result.output
    assert "--force" in result.output


def test_force_overwrites_the_edits_made_in_canvas(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    pages = FakePages(fake, 101)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nRead chapter 16.\n")
    run(fake, data_dir, "push", "bana4080-001", str(page))
    pages.pages["week-6"]["body"] = "<p>Edited in Canvas.</p>"
    fake.requests.clear()

    result = run(fake, data_dir, "push", "bana4080-001", str(page), "--force")

    assert result.exit_code == 0, result.output
    assert writes(fake) == [("PUT", "/courses/101/pages/week-6", {"wiki_page": {"title": "Week 6", "body": "<p>Read chapter 16.</p>\n"}})]


def test_push_stops_when_a_page_with_the_same_title_was_never_pushed_from_here(
    fake: FakeCanvas, repo: Path, data_dir: Path
) -> None:
    pages = FakePages(fake, 101)
    pages.add("Week 6", "<p>Made by hand in Canvas.</p>")
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nFrom the repo.\n")

    result = run(fake, data_dir, "push", "bana4080-001", str(page))

    assert result.exit_code != 0
    assert writes(fake) == []
    assert "'Week 6' in bana4080-001-full already exists in Canvas and was never pushed from here" in result.output
    assert "-<p>Made by hand in Canvas.</p>" in result.output
    assert "+<p>From the repo.</p>" in result.output


def test_dry_run_shows_what_would_happen_in_each_course_of_an_offering_and_sends_nothing(
    fake: FakeCanvas, repo: Path, data_dir: Path
) -> None:
    FakePages(fake, 101)
    FakePages(fake, 102).add("Week 6", "<p>Old.</p>")
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nNew.\n")

    result = run(fake, data_dir, "push", "bana4080", str(page), "--dry-run", "--force")

    assert result.exit_code == 0, result.output
    assert writes(fake) == []
    assert not data_dir.exists()
    assert "Would create Draft page 'Week 6' in bana4080-001-full" in result.output
    assert "Would update Draft page 'Week 6' in bana4080-002-full" in result.output
    assert "Dry run: nothing pushed." in result.output


def test_push_to_an_offering_creates_the_page_in_every_course(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    FakePages(fake, 101)
    FakePages(fake, 102)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nNew.\n")

    result = run(fake, data_dir, "push", "bana4080", str(page))

    assert result.exit_code == 0, result.output
    assert [(method, path) for method, path, _ in writes(fake)] == [("POST", "/courses/101/pages"), ("POST", "/courses/102/pages")]


def test_a_released_page_is_updated_only_after_confirming_it(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    pages = FakePages(fake, 101)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nFirst.\n")
    run(fake, data_dir, "push", "bana4080-001", str(page))
    pages.pages["week-6"]["published"] = True
    write(page, "# Week 6\n\nSecond.\n")
    fake.requests.clear()

    declined = run(fake, data_dir, "push", "bana4080-001", str(page), answer="n\n")

    assert declined.exit_code == 0, declined.output
    assert "'Week 6' in bana4080-001-full is already Released: 42 students will see the change at once. Update it?" in declined.output
    assert writes(fake) == []

    accepted = run(fake, data_dir, "push", "bana4080-001", str(page), answer="y\n")

    assert accepted.exit_code == 0, accepted.output
    assert writes(fake) == [("PUT", "/courses/101/pages/week-6", {"wiki_page": {"title": "Week 6", "body": "<p>Second.</p>\n"}})]
    assert "Updated Released page 'Week 6' in bana4080-001-full" in accepted.output


def test_rename_from_renames_the_pushed_page_instead_of_making_a_second_one(
    fake: FakeCanvas, repo: Path, data_dir: Path
) -> None:
    pages = FakePages(fake, 101)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nText.\n")
    run(fake, data_dir, "push", "bana4080-001", str(page))
    write(page, "# Week 6: Functions\n\nText.\n")
    fake.requests.clear()

    result = run(fake, data_dir, "push", "bana4080-001", str(page), "--rename-from", "Week 6")

    assert result.exit_code == 0, result.output
    assert writes(fake) == [
        ("PUT", "/courses/101/pages/week-6", {"wiki_page": {"title": "Week 6: Functions", "body": "<p>Text.</p>\n"}})
    ]
    assert len(pages.pages) == 1
    assert "Renamed Draft page 'Week 6' to 'Week 6: Functions' in bana4080-001-full" in result.output


def pushed_html(fake: FakeCanvas, data_dir: Path, page: Path) -> str:
    FakePages(fake, 101)
    result = run(fake, data_dir, "push", "bana4080-001", str(page))
    assert result.exit_code == 0, result.output
    [body] = [body for _, path, body in writes(fake) if path.endswith("/pages")]
    return str(body["wiki_page"]["body"])


def test_a_quarto_title_comes_from_its_front_matter(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    page = write(repo / "book" / "intro.qmd", '---\ntitle: "Getting Started"\nformat: html\n---\n\nWelcome.\n')

    html = pushed_html(fake, data_dir, page)

    assert html == "<p>Welcome.</p>\n"
    [(_, _, body)] = writes(fake)
    assert body["wiki_page"]["title"] == "Getting Started"


def test_quarto_code_is_shown_highlighted_and_never_run(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    page = write(
        repo / "book" / "loops.qmd",
        "# Loops\n\n```{python}\n#| echo: true\nfor x in range(3):\n    print(x)\n```\n",
    )

    html = pushed_html(fake, data_dir, page)

    assert "#|" not in html
    assert html.startswith("<pre style=")
    assert '<span style="color: #008000; font-weight: bold">for</span>' in html  # Python keywords are coloured
    assert "print" in html
    assert "<code>" in html


def test_headings_lists_tables_and_links_keep_their_shape(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    page = write(
        repo / "book" / "module-06-overview.qmd",
        "# Module 6 {.unnumbered}\n\n"
        "## Learning Objectives {.unnumbered}\n\n"
        "- Use `if` statements\n- Write loops\n\n"
        "| Resource | Link |\n|---|---|\n| Slides | [View](https://example.edu/w6.html){target=\"_blank\"} |\n\n"
        "![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)\n",
    )

    html = pushed_html(fake, data_dir, page)

    assert "<h2>Learning Objectives</h2>" in html
    assert "<li>Use <code>if</code> statements</li>" in html
    assert "<table>" in html and "<th>Resource</th>" in html
    assert '<a href="https://example.edu/w6.html" target="_blank">View</a>' in html
    assert '<img src="https://colab.research.google.com/assets/colab-badge.svg" alt="Open in Colab" />' in html


def test_a_callout_becomes_a_styled_box_with_its_title(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    page = write(
        repo / "book" / "tips.qmd",
        '# Tips\n\n::: {.callout-warning title="Watch out"}\nSave your work **often**.\n:::\n\n::: {.callout-tip}\n## Pro tip\nUse shortcuts.\n:::\n',
    )

    html = pushed_html(fake, data_dir, page)

    assert html.count('<div style="border-left: 4px solid') == 2
    assert "<p><strong>Watch out</strong></p>\n<p>Save your work <strong>often</strong>.</p>" in html
    assert "<p><strong>Pro tip</strong></p>\n<p>Use shortcuts.</p>" in html
    assert ":::" not in html


@pytest.fixture
def file_upload(fake: FakeCanvas) -> FakeCanvas:
    """Canvas's three-step file upload into Course 101."""
    fake.routes["POST /courses/101/folders"] = {"id": 77, "name": "connector-images", "hidden": True}
    fake.routes["POST /courses/101/files"] = {
        "upload_url": "https://uploads.example.com/files/abc",
        "upload_params": {"key": "value"},
    }
    fake.routes["POST /files/abc"] = lambda request: httpx.Response(201, json={"id": 555, "display_name": "chart.png"})
    return fake


def test_a_local_image_is_uploaded_once_to_a_hidden_course_folder(
    file_upload: FakeCanvas, repo: Path, data_dir: Path
) -> None:
    fake = file_upload
    write(repo / "book" / "images" / "chart.png", "PNG bytes")
    page = write(repo / "book" / "week-6.md", "# Week 6\n\n![Sales chart](images/chart.png)\n")

    html = pushed_html(fake, data_dir, page)

    assert '<img src="/courses/101/files/555/preview" alt="Sales chart" />' in html
    folder = next(r for r in fake.requests if r.url.path.endswith("/courses/101/folders"))
    assert json.loads(folder.content) == {"name": "connector-images", "parent_folder_path": "/", "hidden": True}
    upload = next(r for r in fake.requests if r.url.host == "uploads.example.com")
    assert "Authorization" not in upload.headers  # the token never goes to the storage host
    assert b"PNG bytes" in upload.content

    write(page, "# Week 6\n\nNew text.\n\n![Sales chart](images/chart.png)\n")
    fake.requests.clear()
    result = run(fake, data_dir, "push", "bana4080-001", str(page))

    assert result.exit_code == 0, result.output
    assert [(method, path) for method, path, _ in writes(fake)] == [("PUT", "/courses/101/pages/week-6")]


def test_push_stops_when_a_local_image_is_missing(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    FakePages(fake, 101)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\n![Chart](images/missing.png)\n")

    result = run(fake, data_dir, "push", "bana4080-001", str(page))

    assert result.exit_code != 0
    assert "images/missing.png" in result.output
    assert writes(fake) == []


def test_release_publishes_a_pushed_page_in_every_course_after_one_confirmation(
    fake: FakeCanvas, repo: Path, data_dir: Path
) -> None:
    first, second = FakePages(fake, 101), FakePages(fake, 102)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nText.\n")
    run(fake, data_dir, "push", "bana4080", str(page))
    fake.requests.clear()

    dry = run(fake, data_dir, "release", "bana4080", str(page), "--dry-run")
    declined = run(fake, data_dir, "release", "bana4080", str(page), answer="n\n")

    assert dry.exit_code == 0 and declined.exit_code == 0, declined.output
    assert "Dry run: nothing released." in dry.output
    assert "Release page 'Week 6' in bana4080-001-full, bana4080-002-full? 80 students will see it" in declined.output
    assert writes(fake) == []

    accepted = run(fake, data_dir, "release", "bana4080", str(page), answer="y\n")

    assert accepted.exit_code == 0, accepted.output
    assert writes(fake) == [
        ("PUT", "/courses/101/pages/week-6", {"wiki_page": {"published": True}}),
        ("PUT", "/courses/102/pages/week-6", {"wiki_page": {"published": True}}),
    ]
    assert first.pages["week-6"]["published"] and second.pages["week-6"]["published"]
    assert "Released page 'Week 6' in bana4080-001-full, bana4080-002-full." in accepted.output


def test_release_skips_courses_where_the_page_is_already_released(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    FakePages(fake, 101).add("Week 6", "<p>Text.</p>", published=True)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nText.\n")

    result = run(fake, data_dir, "release", "bana4080-001", str(page))

    assert result.exit_code == 0, result.output
    assert "'Week 6' in bana4080-001-full is already Released." in result.output
    assert writes(fake) == []


def test_release_refuses_an_item_that_was_never_pushed(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    FakePages(fake, 101)
    page = write(repo / "book" / "week-6.md", "# Week 6\n\nText.\n")

    result = run(fake, data_dir, "release", "bana4080-001", str(page), answer="y\n")

    assert result.exit_code != 0
    assert "bana4080-001-full has no page titled 'Week 6'. Push it first." in result.output
    assert writes(fake) == []
