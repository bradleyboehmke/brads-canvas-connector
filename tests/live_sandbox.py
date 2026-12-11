"""The guard the live tests run behind: the Course they write to must be a
Sandbox, and it must have no students."""

from canvas_connector.client import CanvasClient
from canvas_connector.courses import Course, CourseCatalog
from canvas_connector.roster import list_students


class NotASafeSandbox(Exception):
    pass


def safe_sandbox(client: CanvasClient, name: str) -> Course:
    """The Sandbox named `name`, or NotASafeSandbox if it is a real Course or has any student."""
    course = CourseCatalog.load(client).resolve_one(name)
    if not course.is_sandbox:
        raise NotASafeSandbox(f"{name} is not a Sandbox; live tests run only in a Sandbox.")
    students = len(list_students(client, course))
    if students:
        noun = "student" if students == 1 else "students"
        raise NotASafeSandbox(f"{name} has {students} {noun}; live tests run only in a Sandbox with none.")
    return course
