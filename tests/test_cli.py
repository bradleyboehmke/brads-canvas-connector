"""The `canvas` command, run end to end against a fake Canvas."""

import json
from typing import Any

import pytest
from click.testing import CliRunner, Result

from canvas_connector.cli import cli
from fake_canvas import FakeCanvas, saved


@pytest.fixture
def fake() -> FakeCanvas:
    return FakeCanvas(
        {
            "/courses": saved("courses"),
            "/courses/102/assignments": saved("assignments"),
            "/courses/102/users": saved("students"),
            "/courses/102/group_categories": saved("group_categories"),
            "/courses/102/groups": saved("groups"),
            "/groups/401/users": saved("group_401_users"),
            "/groups/402/users": saved("group_402_users"),
        }
    )


def canvas(fake: FakeCanvas, *args: str) -> Result:
    return CliRunner().invoke(cli, list(args), obj={"client": fake.client()})


def canvas_json(fake: FakeCanvas, *args: str) -> Any:
    result = canvas(fake, *args, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


# --- setup and errors ------------------------------------------------------


def test_missing_token_is_a_clear_error_not_a_traceback() -> None:
    result = CliRunner().invoke(cli, ["courses"], env={"CANVAS_API_TOKEN": "", "CANVAS_BASE_URL": ""})
    assert result.exit_code == 1
    assert "CANVAS_API_TOKEN is not set" in result.stderr
    assert "Traceback" not in result.output


def test_help_works_without_credentials() -> None:
    result = CliRunner().invoke(cli, ["courses", "--help"], env={"CANVAS_API_TOKEN": "", "CANVAS_BASE_URL": ""})
    assert result.exit_code == 0
    assert "--term" in result.stdout


def test_unknown_course_name_is_a_clear_error(fake: FakeCanvas) -> None:
    result = canvas(fake, "assignments", "bana9999-001")
    assert result.exit_code == 1
    assert "No Course or Offering named 'bana9999-001' in 26FS" in result.stderr


def test_offering_given_to_a_one_course_command_lists_its_courses(fake: FakeCanvas) -> None:
    result = canvas(fake, "assignments", "bana4080")
    assert result.exit_code == 1
    assert "bana4080-001" in result.stderr and "bana4080-002" in result.stderr


def test_read_commands_never_write_to_canvas(fake: FakeCanvas) -> None:
    for args in (["courses"], ["assignments", "bana4080-002"], ["rubric", "bana4080-002", "Lab 1"],
                 ["roster", "bana4080-002"], ["groups", "bana4080-002"]):
        assert canvas(fake, *args).exit_code == 0
    assert {r.method for r in fake.requests} == {"GET"}


# --- courses ---------------------------------------------------------------


def test_courses_lists_the_default_terms_courses_with_their_offerings(fake: FakeCanvas) -> None:
    courses = canvas_json(fake, "courses")
    assert [(c["name"], c["offering"], c["part_of_term"]) for c in courses] == [
        ("bana4080-001", "bana4080", "Full"),
        ("bana4080-002", "bana4080", "Full"),
        ("bana7025-001", "bana7025", "1st"),
        ("bana7025-002", "bana7025", "1st"),
        ("bana7025-002", "bana7025", "2nd"),
        ("boehmkbcs-sandbox-001", None, None),
    ]
    assert courses[-1]["sandbox"] is True


def test_courses_for_another_term_shows_unpublished_courses(fake: FakeCanvas) -> None:
    courses = canvas_json(fake, "courses", "--term", "27SS")
    assert [(c["name"], c["published"], c["canvas_id"]) for c in courses][0] == ("bana4080-001", False, 301)


def test_courses_heading_shows_the_term_in_its_standard_form(fake: FakeCanvas) -> None:
    assert "Courses in 27SS:" in canvas(fake, "courses", "--term", "27ss").stdout


def test_courses_human_output_names_the_term(fake: FakeCanvas) -> None:
    result = canvas(fake, "courses")
    assert result.exit_code == 0
    assert "26FS" in result.stdout
    assert "PART OF TERM" in result.stdout
    assert "bana4080-002" in result.stdout
    assert "(26FS-Full) DATA MINING AND ANALYSIS (002)" in result.stdout


# --- assignments -----------------------------------------------------------


def test_assignments_lists_what_i_need_to_pick_one(fake: FakeCanvas) -> None:
    lab, project, discussion, _reflection = canvas_json(fake, "assignments", "bana4080-002")
    assert lab == {
        "canvas_id": 5001,
        "name": "Lab 1: Exploring Data",
        "points_possible": 20.0,
        "due_at": "2026-09-05T03:59:00Z",
        "submission_types": ["online_upload"],
        "graded_as_group": False,
        "group_set_id": None,
        "graded_individually": False,
        "has_rubric": True,
        "published": True,
    }
    assert project["graded_as_group"] is True and project["group_set_id"] == 40 and project["has_rubric"] is False and project["due_at"] is None
    assert discussion["submission_types"] == ["discussion_topic"]


def test_assignments_human_output_shows_group_and_rubric_flags(fake: FakeCanvas) -> None:
    result = canvas(fake, "assignments", "bana4080-002")
    assert result.exit_code == 0
    assert "bana4080-002" in result.stdout
    project_line = next(line for line in result.stdout.splitlines() if "Team Project Proposal" in line)
    assert "group" in project_line and "online_text_entry, online_url" in project_line


# --- rubric ----------------------------------------------------------------


def test_rubric_shows_criteria_points_and_ratings(fake: FakeCanvas) -> None:
    rubric = canvas_json(fake, "rubric", "bana4080-002", "Lab 1: Exploring Data")
    assert rubric["assignment"] == {"canvas_id": 5001, "name": "Lab 1: Exploring Data", "points_possible": 20.0}
    code_runs, interpretation = rubric["criteria"]
    assert code_runs["description"] == "Code runs"
    assert code_runs["points"] == 10.0
    assert code_runs["long_description"] == "Notebook runs top to bottom without errors."
    assert [(r["description"], r["points"]) for r in code_runs["ratings"]] == [
        ("Full marks", 10.0),
        ("Minor errors", 5.0),
        ("Does not run", 0.0),
    ]
    assert interpretation["description"] == "Interpretation"


def test_rubric_assignment_can_be_named_by_part_of_its_name_or_its_id(fake: FakeCanvas) -> None:
    assert canvas_json(fake, "rubric", "bana4080-002", "lab 1")["assignment"]["canvas_id"] == 5001
    assert canvas_json(fake, "rubric", "bana4080-002", "5001")["assignment"]["canvas_id"] == 5001


def test_rubric_for_an_assignment_without_one_says_so(fake: FakeCanvas) -> None:
    assert canvas_json(fake, "rubric", "bana4080-002", "Team Project")["criteria"] == []
    result = canvas(fake, "rubric", "bana4080-002", "Team Project")
    assert result.exit_code == 0
    assert "no rubric" in result.stdout.lower()


def test_rubric_human_output_lists_each_criterion_with_its_points(fake: FakeCanvas) -> None:
    result = canvas(fake, "rubric", "bana4080-002", "Lab 1")
    assert "Code runs (10 pts)" in result.stdout
    assert "Minor errors: 5" in result.stdout


def test_assignment_name_matching_several_assignments_is_an_error(fake: FakeCanvas) -> None:
    result = canvas(fake, "rubric", "bana4080-002", "e")
    assert result.exit_code == 1
    assert "matches 4 assignments" in result.stderr


def test_unknown_assignment_is_an_error(fake: FakeCanvas) -> None:
    result = canvas(fake, "rubric", "bana4080-002", "Final Exam")
    assert result.exit_code == 1
    assert "No assignment matching 'Final Exam' in bana4080-002" in result.stderr


# --- roster and groups -----------------------------------------------------


def test_roster_lists_only_students_sorted_by_last_name(fake: FakeCanvas) -> None:
    students = canvas_json(fake, "roster", "bana4080-002")
    assert [s["name"] for s in students] == ["Jordan Ellis", "Riley Moss", "Avery Quinn"]
    assert students[0] == {
        "canvas_id": 12,
        "name": "Jordan Ellis",
        "sortable_name": "Ellis, Jordan",
        "login_id": "ellisjr",
        "email": "ellisjr@example.edu",
    }
    assert students[1]["email"] is None
    roster_request = next(r for r in fake.requests if r.url.path.endswith("/courses/102/users"))
    assert roster_request.url.params.get_list("enrollment_type[]") == ["student"]


def test_roster_human_output_counts_students(fake: FakeCanvas) -> None:
    result = canvas(fake, "roster", "bana4080-002")
    assert "3 students" in result.stdout
    assert "Ellis, Jordan" in result.stdout


def test_groups_list_each_group_with_its_set_and_members(fake: FakeCanvas) -> None:
    groups = canvas_json(fake, "groups", "bana4080-002")
    assert groups == [
        {"canvas_id": 401, "name": "Team 1", "group_set": "Project Teams",
         "members": [{"canvas_id": 12, "name": "Jordan Ellis"}, {"canvas_id": 11, "name": "Avery Quinn"}]},
        {"canvas_id": 402, "name": "Team 2", "group_set": "Project Teams",
         "members": [{"canvas_id": 13, "name": "Riley Moss"}]},
    ]


def test_groups_human_output_shows_members_under_each_group(fake: FakeCanvas) -> None:
    result = canvas(fake, "groups", "bana4080-002")
    assert "Project Teams" in result.stdout
    assert "Team 1: Jordan Ellis, Avery Quinn" in result.stdout


def test_course_with_no_groups_says_so(fake: FakeCanvas) -> None:
    fake.routes["/courses/102/groups"] = []
    result = canvas(fake, "groups", "bana4080-002")
    assert result.exit_code == 0
    assert "No groups" in result.stdout
