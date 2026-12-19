"""The Claude Code plugin shipped in this repo: its manifests load, and every
`canvas` command its skills tell Claude to run exists with those options."""

import json
import re
from pathlib import Path

import click
import pytest

from canvas_connector.cli import cli

ROOT = Path(__file__).parent.parent
SKILLS = sorted((ROOT / "skills").glob("*/SKILL.md"))


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text()
    assert text.startswith("---\n"), f"{path} has no frontmatter"
    head = text.split("---\n")[1]
    return dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)


def test_the_marketplace_offers_this_repo_as_the_plugin() -> None:
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    (listed,) = marketplace["plugins"]
    assert listed["name"] == plugin["name"]
    assert listed["source"] == "./"


def test_the_grade_assignment_skill_runs_only_when_typed() -> None:
    meta = frontmatter(ROOT / "skills" / "grade-assignment" / "SKILL.md")
    assert meta["name"] == "grade-assignment"
    assert meta["disable-model-invocation"] == "true"


def test_the_grading_skill_says_using_claude_on_real_student_work_depends_on_uc_policy() -> None:
    text = (ROOT / "skills" / "grade-assignment" / "SKILL.md").read_text()
    assert "UC policy" in text


def test_the_check_notebooks_skill_runs_only_when_typed_and_says_uc_policy() -> None:
    path = ROOT / "skills" / "check-notebooks" / "SKILL.md"
    meta = frontmatter(path)
    assert meta["name"] == "check-notebooks"
    assert meta["disable-model-invocation"] == "true"
    text = path.read_text()
    for step in ("UC policy", "canvas notebooks", "notebook-review.md", "never run"):
        assert step in text
    gate = text.index("Pass the UC policy gate")
    assert gate < text.index("quiz-answers.md"), "no student file is read before Brad clears the Course"


def commands_in(path: Path) -> list[str]:
    return re.findall(r"`(canvas [^`]+)`", path.read_text())


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.parent.name)
def test_every_canvas_command_a_skill_runs_exists_with_its_options(skill: Path) -> None:
    commands = [c for page in sorted(skill.parent.glob("*.md")) for c in commands_in(page)]
    assert commands, f"{skill} runs no canvas commands"
    for line in commands:
        words = line.split()
        command = cli.commands.get(words[1]) if len(words) > 1 else None
        assert isinstance(command, click.Command), f"{skill.parent.name}: no command in `{line}`"
        rest = words[2:]
        while isinstance(command, click.Group) and rest and rest[0] in command.commands:  # e.g. `canvas desk save`
            command, rest = command.commands[rest[0]], rest[1:]
        options = {opt for param in command.params for opt in param.opts}
        for word in rest:
            if word.startswith("--"):
                assert word in options, f"{skill.parent.name}: `{line}` uses {word}, which {command.name} lacks"


def test_the_voice_skill_loads_on_its_own_whenever_claude_writes_for_students() -> None:
    meta = frontmatter(ROOT / "skills" / "brads-voice" / "SKILL.md")
    assert meta["name"] == "brads-voice"
    assert "disable-model-invocation" not in meta
    assert "Canvas" in meta["description"]


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.parent.name)
def test_a_skill_never_writes_the_em_dash_it_tells_claude_to_remove(skill: Path) -> None:
    assert "—" not in skill.read_text()


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.parent.name)
def test_every_skill_also_loads_in_sessions_started_in_this_repo(skill: Path) -> None:
    linked = ROOT / ".claude" / "skills" / skill.parent.name
    assert linked.is_symlink(), f"{linked} should link to {skill.parent}"
    assert linked.resolve() == skill.parent.resolve()


def test_the_grading_skill_sends_a_quiz_to_its_own_branch() -> None:
    skill = ROOT / "skills" / "grade-assignment"
    assert "[quiz.md](quiz.md)" in (skill / "SKILL.md").read_text()
    branch = (skill / "quiz.md").read_text()
    for step in ("Grading guide", "canvas matches", "TA comparison"):
        assert step in branch
    assert "—" not in branch
    assert "$CANVAS_DATA_DIR" in branch, "the branch says every result goes in the Student data folder"
