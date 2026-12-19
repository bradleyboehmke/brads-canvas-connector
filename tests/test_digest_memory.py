import json
from datetime import datetime, timezone

import httpx
import pytest

from canvas_connector.digest_memory import CourseMemory, DamagedMemory, Memory, load_memory, save_memory
from fake_canvas import FakeCanvas

FOLDER = {"id": 40, "full_name": "my files/course-desk", "name": "course-desk"}
FILE = {"id": 9, "display_name": "digest-state.json", "url": "https://canvas.example.edu/files/9/download"}


def with_file(content: bytes) -> FakeCanvas:
    return FakeCanvas({
        "/users/self/folders/by_path/course-desk": [{"id": 1, "name": "my files"}, FOLDER],
        "/folders/40/files": [FILE],
        "/files/9/download": lambda r: httpx.Response(200, content=content),
    })


def stored_upload(fake: FakeCanvas) -> bytes:
    """The JSON bytes sent to the storage host."""
    upload = next(r for r in fake.requests if r.url.host == "uploads.example.com")
    body = upload.content
    start = body.rindex(b"{", 0, body.index(b'"version"'))
    return body[start: body.rindex(b"}") + 1]


def accepting_uploads(fake: FakeCanvas) -> FakeCanvas:
    fake.routes["POST /users/self/files"] = {"upload_url": "https://uploads.example.com/files/abc", "upload_params": {}}
    fake.routes["POST /files/abc"] = lambda r: httpx.Response(201, json={"id": 9, "display_name": "digest-state.json"})
    return fake


def test_no_folder_means_an_empty_memory() -> None:
    assert load_memory(FakeCanvas().client()) == Memory()


def test_memory_round_trips_through_canvas_files() -> None:
    memory = Memory(
        last_full_run=datetime(2027, 1, 12, 12, 5, tzinfo=timezone.utc),
        window_start=datetime(2027, 1, 11, 12, 0, tzinfo=timezone.utc),
        courses={1932720: CourseMemory("bana4080-001-full", [{"id": 5, "name": "Ada Lovelace"}],
                                       [{"id": 5, "name": "Ada Lovelace"}], [777])},
    )
    fake = accepting_uploads(with_file(b"{}"))
    save_memory(fake.client(), memory)
    assert load_memory(with_file(stored_upload(fake)).client()) == memory


def test_saving_creates_the_folder_once_and_overwrites_the_file() -> None:
    fake = accepting_uploads(FakeCanvas({"POST /users/self/folders": {"id": 40, "name": "course-desk"}}))
    save_memory(fake.client(), Memory())
    folder = next(r for r in fake.requests if r.url.path.endswith("/users/self/folders"))
    assert json.loads(folder.content) == {"name": "course-desk", "parent_folder_path": "/"}
    ticket = next(r for r in fake.requests if r.url.path.endswith("/users/self/files"))
    assert json.loads(ticket.content)["on_duplicate"] == "overwrite"
    assert json.loads(ticket.content)["parent_folder_id"] == 40

    existing = accepting_uploads(with_file(b"{}"))
    save_memory(existing.client(), Memory())
    assert not any(r.method == "POST" and r.url.path.endswith("/users/self/folders") for r in existing.requests)


def test_a_damaged_memory_file_stops_with_an_error_and_is_not_overwritten() -> None:
    fake = with_file(b"{not json")
    with pytest.raises(DamagedMemory) as err:
        load_memory(fake.client())
    assert "course-desk/digest-state.json" in str(err.value)
    assert fake.writes() == []
