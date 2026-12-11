"""The guard in front of the live tests: they run only in a Sandbox with no
students, checked against a fake Canvas here."""

import pytest

from fake_canvas import FakeCanvas, saved
from live_sandbox import NotASafeSandbox, safe_sandbox


def test_a_real_course_is_refused_before_anything_is_written() -> None:
    fake = FakeCanvas({"/courses": saved("courses"), "/courses/102/users": []})
    with pytest.raises(NotASafeSandbox, match="bana4080-002 is not a Sandbox"):
        safe_sandbox(fake.client(), "bana4080-002")
    assert fake.writes() == []


def test_a_sandbox_with_a_student_is_refused() -> None:
    fake = FakeCanvas({"/courses": saved("courses"), "/courses/900/users": saved("students")[:1]})
    with pytest.raises(NotASafeSandbox, match="boehmkbcs-sandbox-001 has 1 student"):
        safe_sandbox(fake.client(), "boehmkbcs-sandbox-001")


def test_a_sandbox_with_no_students_is_used() -> None:
    fake = FakeCanvas({"/courses": saved("courses"), "/courses/900/users": []})
    assert safe_sandbox(fake.client(), "boehmkbcs-sandbox-001").id == 900
