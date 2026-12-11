# brads-canvas-connector

A command-line tool and Claude Code plugin for managing UC courses on Canvas.

![Status: prototype](https://img.shields.io/badge/status-prototype-orange)

## Description

Running several UC courses on Canvas, each split into separate sections, means repeating the same clicks every Term: posting announcements to each section, downloading and grading submissions, entering rubric scores and comments one by one, and rebuilding pages and quizzes. This project replaces that with a `canvas` command and Claude Code workflows. They act on a Course or a whole Offering at once, draft rubric-based feedback for review, and push pages and quizzes from the course repos. Nothing is shown to students until it's explicitly Released, and student data stays outside every repository.

This project is in the design stage, and no code has been written yet. The v1 spec is in [issue #1](https://github.com/bradleyboehmke/brads-canvas-connector/issues/1).

## Installation

There's nothing to install yet. Once built, it will be installed as a global command with `uv`:

```bash
uv tool install git+https://github.com/bradleyboehmke/brads-canvas-connector
```

It reads your Canvas personal access token and Canvas address from the `CANVAS_API_TOKEN` and `CANVAS_BASE_URL` environment variables.

## Documentation

- [v1 spec (issue #1)](https://github.com/bradleyboehmke/brads-canvas-connector/issues/1): user stories, design decisions and testing plan
- [GLOSSARY.md](GLOSSARY.md): the project's vocabulary (Course, Offering, Draft, Release, Feedback file, and so on)
- [docs/adr/](docs/adr/): architecture decision records
- [docs/agents/](docs/agents/): configuration for Claude Code agent skills (issue tracker, triage labels, domain docs)

## Contributing

This is a personal project for managing my own courses. Suggestions are welcome through issues.

## Bugs & Enhancements

Report bugs or request features through [GitHub Issues](https://github.com/bradleyboehmke/brads-canvas-connector/issues).
