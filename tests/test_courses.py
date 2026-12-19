import pytest

from canvas_connector.courses import (
    AmbiguousCourse,
    CourseCatalog,
    CourseNotFound,
)
from fake_canvas import FakeCanvas, saved


@pytest.fixture
def catalog() -> CourseCatalog:
    return CourseCatalog.load(FakeCanvas({"/courses": saved("courses")}).client())


def test_asks_canvas_only_for_courses_i_teach_including_unpublished_ones() -> None:
    fake = FakeCanvas({"/courses": saved("courses")})
    CourseCatalog.load(fake.client())
    params = fake.requests[0].url.params
    assert params["enrollment_type"] == "teacher"
    assert set(params.get_list("state[]")) == {"available", "unpublished", "completed"}


def test_default_term_is_the_latest_term_with_a_published_course(catalog: CourseCatalog) -> None:
    # 27SS exists but is still unpublished; 26SS is older.
    assert catalog.default_term() == "26FS"


def test_course_name_resolves_to_its_section_in_the_default_term(catalog: CourseCatalog) -> None:
    course = catalog.resolve_one("bana4080-002")
    assert course.id == 102
    assert course.short_name == "bana4080-002"
    assert course.term == "26FS"


def test_names_ignore_case(catalog: CourseCatalog) -> None:
    assert catalog.resolve_one("BANA4080-002").id == 102


def test_term_override_reaches_unpublished_courses(catalog: CourseCatalog) -> None:
    assert catalog.resolve_one("bana4080-001", term="27SS").id == 301


def test_offering_resolves_to_every_section_in_the_term(catalog: CourseCatalog) -> None:
    assert [c.id for c in catalog.resolve("bana4080")] == [101, 102]


def test_a_single_section_offering_counts_as_one_course(catalog: CourseCatalog) -> None:
    assert catalog.resolve_one("bana4080", term="27SS").id == 301


def test_offering_where_one_course_is_needed_is_ambiguous(catalog: CourseCatalog) -> None:
    with pytest.raises(AmbiguousCourse) as err:
        catalog.resolve_one("bana4080")
    assert "bana4080-001" in str(err.value) and "bana4080-002" in str(err.value)


def test_same_section_in_two_parts_of_term_is_ambiguous(catalog: CourseCatalog) -> None:
    # Section 002 of BANA 7025 runs in both halves of 26FS.
    with pytest.raises(AmbiguousCourse) as err:
        catalog.resolve_one("bana7025-002")
    assert "bana7025-002-1st" in str(err.value) and "bana7025-002-2nd" in str(err.value)


def test_name_with_part_of_term_picks_one_of_two_same_named_courses(catalog: CourseCatalog) -> None:
    assert catalog.resolve_one("bana7025-002-2nd").id == 203
    assert catalog.resolve_one("BANA7025-002-1st").id == 202


def test_term_is_normalized(catalog: CourseCatalog) -> None:
    assert catalog.resolve_one("bana4080-001", term="27ss").term == "27SS"


def test_unknown_name_lists_the_known_names(catalog: CourseCatalog) -> None:
    with pytest.raises(CourseNotFound) as err:
        catalog.resolve("bana9999")
    assert "bana9999" in str(err.value)
    assert "bana4080-001" in str(err.value)


def test_error_names_the_term_that_was_searched(catalog: CourseCatalog) -> None:
    with pytest.raises(CourseNotFound, match="25FS"):
        catalog.resolve("bana4080-001", term="25FS")


def test_malformed_term_is_rejected(catalog: CourseCatalog) -> None:
    with pytest.raises(ValueError, match="26FS"):
        catalog.resolve("bana4080", term="fall26")


def test_sandbox_resolves_by_its_name_in_any_term(catalog: CourseCatalog) -> None:
    sandbox = catalog.resolve_one("boehmkbcs-sandbox-001", term="27SS")
    assert sandbox.id == 900
    assert sandbox.is_sandbox


def test_term_listing_includes_sandboxes_and_skips_unrecognized_courses(catalog: CourseCatalog) -> None:
    names = [c.short_name for c in catalog.courses()]
    assert names == [
        "bana4080-001",
        "bana4080-002",
        "bana7025-001",
        "bana7025-002",
        "bana7025-002",
        "boehmkbcs-sandbox-001",
    ]


def test_course_knows_its_part_of_term(catalog: CourseCatalog) -> None:
    assert catalog.resolve_one("bana4080-002").part_of_term == "Full"
    assert catalog.resolve_one("bana7025-001").part_of_term == "1st"


def test_course_knows_its_offering(catalog: CourseCatalog) -> None:
    assert catalog.resolve_one("bana4080-002").offering == "bana4080"


# --- Active Courses (daily digest) ---

from datetime import datetime, timezone  # noqa: E402
from typing import Any  # noqa: E402

from canvas_connector.courses import parse_course  # noqa: E402


def raw_course(cid: int, name: str, code: str, state: str = "available") -> dict[str, Any]:
    return {"id": cid, "name": name, "course_code": code, "workflow_state": state}


def active_catalog() -> CourseCatalog:
    raws = [
        raw_course(1, "(27SS-1st) DATA WRANGLING (001)", "2271-1_22BANA7025001"),
        raw_course(2, "(26FS-1st) MACHINE LEARNING DESIGN (001)", "2268-1_22BANA7075001"),
        raw_course(3, "(27SS-Full) DATA MINING AND ANALYSIS (002)", "2271-1_22BANA4080002", state="unpublished"),
        raw_course(4, "(25FS-Full) DATA MINING AND ANALYSIS (001)", "2258-1_22BANA4080001", state="completed"),
        raw_course(5, "boehmkbc's Sandbox 001", "Sandbox", state="unpublished"),
        raw_course(6, "(27SU-Full) DATA MINING AND ANALYSIS (001)", "2275-1_22BANA4080001"),
    ]
    parsed = [parse_course(r) for r in raws]
    return CourseCatalog([c for c in parsed if c is not None])


def ids_active_at(year: int, month: int, day: int, hour: int = 17) -> list[int]:
    return [c.id for c in active_catalog().active(datetime(year, month, day, hour, tzinfo=timezone.utc))]


def test_spring_courses_are_active_from_jan_4_to_may_15() -> None:
    assert ids_active_at(2027, 2, 1) == [3, 1]  # sorted by qualified name; unpublished counts
    assert ids_active_at(2027, 1, 4) == [3, 1]
    assert ids_active_at(2027, 5, 15) == [3, 1]
    assert ids_active_at(2027, 5, 16) == []


def test_fall_courses_are_active_from_aug_15_to_dec_31_eastern() -> None:
    assert ids_active_at(2026, 12, 20) == [2]
    assert ids_active_at(2027, 1, 1, hour=3) == [2]  # still Dec 31 in Eastern time
    assert ids_active_at(2027, 1, 2) == []  # winter break: nothing
    assert ids_active_at(2026, 8, 14) == []


def test_summer_courses_are_never_active() -> None:
    assert 6 not in ids_active_at(2027, 6, 15)


def test_active_with_a_term_returns_that_terms_courses_whatever_the_date() -> None:
    now = datetime(2027, 2, 1, 12, tzinfo=timezone.utc)
    assert [c.id for c in active_catalog().active(now, term="26FS")] == [2]
