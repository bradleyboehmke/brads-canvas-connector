"""The guard the live tests run behind: the Course they write to must be a
Sandbox, and it must have no students in any enrollment state."""

from canvas_connector.client import CanvasClient
from canvas_connector.courses import Course, CourseCatalog
from canvas_connector.wording import plural

ENROLLMENT_STATES = ["active", "invited", "creation_pending", "inactive", "completed", "rejected", "deleted"]


class NotASafeSandbox(Exception):
    pass


def safe_sandbox(client: CanvasClient, name: str) -> Course:
    """The Sandbox named `name`, or NotASafeSandbox if it is a real Course or has any student."""
    course = CourseCatalog.load(client).resolve_one(name)
    if not course.is_sandbox:
        raise NotASafeSandbox(f"{name} is not a Sandbox; live tests run only in a Sandbox.")
    students = client.get_all(
        f"/courses/{course.id}/users",
        {"enrollment_type[]": ["student"], "enrollment_state[]": ENROLLMENT_STATES},
    )
    if students:
        raise NotASafeSandbox(f"{name} has {plural(len(students), 'student')}; live tests run only in a Sandbox with none.")
    return course
