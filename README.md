# brads-canvas-connector

A command-line tool and Claude Code plugin for managing UC courses on Canvas.

![Status: prototype](https://img.shields.io/badge/status-prototype-orange)

## Description

Running several UC courses on Canvas, each split into separate sections, means repeating the same clicks every Term: posting announcements to each section, downloading and grading submissions, entering rubric scores and comments one by one, and rebuilding pages and quizzes. This project replaces that with a `canvas` command and Claude Code workflows. They act on a Course or a whole Offering at once, draft rubric-based feedback for review, and push pages and quizzes from the course repos. Nothing is shown to students until it's explicitly Released, and student data stays outside every repository.

This project is being built in stages from the v1 spec in [issue #1](https://github.com/bradleyboehmke/brads-canvas-connector/issues/1). Stage 1 (read-only commands with Course name resolution) and Stage 2 (announcements) are done. Submissions, grading and content push come next.

## Installation

Install it as a global command with `uv`:

```bash
uv tool install git+https://github.com/bradleyboehmke/brads-canvas-connector
```

It reads your Canvas personal access token and Canvas address from the `CANVAS_API_TOKEN` and `CANVAS_BASE_URL` environment variables.

## Usage

Courses are named by course number and section (`bana4080-001`), and Offerings by course number alone (`bana4080`). Sandboxes are named by their title (`boehmkbcs-sandbox-001`). Commands use the latest Term with a published Course unless you pass `--term 27SS`.

```bash
canvas courses                          # this Term's Courses and Offerings, plus Sandboxes
canvas courses --term 27SS              # next Term's Courses, published or not
canvas assignments bana4080-001         # points, due dates, submission types, group and rubric flags
canvas rubric bana4080-001 "Week 5"     # criteria and ratings; name an assignment by id, name or part of it
canvas roster bana4080-001              # students
canvas groups bana4080-001              # groups and their members
```

Add `--json` to any of these for machine-readable output.

Announcements go to one Course or every Course in an Offering. Each one shows a preview of the text, the Courses and how many students will see it, then releases it only after you confirm. Write the text inline, or in a markdown file whose leading `# heading` is the title:

```bash
canvas announce bana4080 --title "Exam 2 moved" --message "Exam 2 is now **Friday**."
canvas announce bana4080-001 --file week5.md --at "2026-12-15 09:00"   # scheduled, in local time
canvas announce bana4080 --file week5.md --dry-run                      # preview only, releases nothing
```

## Development

```bash
uv sync
uv run pytest     # never contacts Canvas: tests use saved responses in tests/fixtures/canvas/
uv run mypy
```

## Documentation

- [v1 spec (issue #1)](https://github.com/bradleyboehmke/brads-canvas-connector/issues/1): user stories, design decisions and testing plan
- [GLOSSARY.md](GLOSSARY.md): the project's vocabulary (Course, Offering, Draft, Release, Feedback file, and so on)
- [docs/adr/](docs/adr/): architecture decision records
- [docs/agents/](docs/agents/): configuration for Claude Code agent skills (issue tracker, triage labels, domain docs)

## Contributing

This is a personal project for managing my own courses. Suggestions are welcome through issues.

## Bugs & Enhancements

Report bugs or request features through [GitHub Issues](https://github.com/bradleyboehmke/brads-canvas-connector/issues).
