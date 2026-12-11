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
