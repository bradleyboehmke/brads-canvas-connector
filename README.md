# brads-canvas-connector

A command-line tool and Claude Code plugin for managing UC courses on Canvas.

![Status: prototype](https://img.shields.io/badge/status-prototype-orange)

## Description

Running several UC courses on Canvas, each split into separate sections, means repeating the same clicks every Term: posting announcements to each section, downloading and grading submissions, entering rubric scores and comments one by one, and rebuilding pages and quizzes. This project replaces that with a `canvas` command and Claude Code workflows. They act on a Course or a whole Offering at once, draft rubric-based feedback for review, and push pages and quizzes from the course repos. Nothing is shown to students until it's explicitly Released, and student data stays outside every repository.

This project is being built in stages from the v1 spec in [issue #1](https://github.com/bradleyboehmke/brads-canvas-connector/issues/1). Stage 1 (read-only commands with Course name resolution), Stage 2 (announcements), Stage 3 (downloading submissions), Stage 4 (grades: Feedback files, upload, Release and CSV), Stage 5 (pushing pages and quizzes) and the Claude Code grading skill are done.

## Installation

Install it as a global command with `uv`:

```bash
uv tool install git+https://github.com/bradleyboehmke/brads-canvas-connector
```

Add the Claude Code plugin, which holds the grading skill, from inside Claude Code:

```text
/plugin marketplace add bradleyboehmke/brads-canvas-connector
/plugin install canvas-connector@brads-canvas-connector
```

It reads your Canvas personal access token and Canvas address from the `CANVAS_API_TOKEN` and `CANVAS_BASE_URL` environment variables. Downloaded submissions, Feedback files and gradebooks go in the Student data folder named by `CANVAS_DATA_DIR`, which must be outside every git repository ([ADR 0001](docs/adr/0001-student-data-outside-repos.md)); the connector refuses a folder inside one.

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

Submissions download into the Student data folder, one folder per student (or per group on a group assignment) holding the latest attempt:

```bash
canvas download bana4080-001 "Lab 1"   # run again any time to pick up late submissions
```

Files a student attached to a comment on their submission are saved too, as `comment-<name>`. For a quiz, each folder also gets `quiz-answers.md`, holding the latest attempt's answers as plain text, one section per question in quiz order, with each question's score (or "not scored yet") and any comment on it, and any file uploaded as an answer is saved as `question-<n>-<name>`.

```text
$CANVAS_DATA_DIR/26FS/bana4080-001-full/lab-1-exploring-data/
├── submissions.md            # who submitted when, late or not, submitted links, and who is missing
└── submissions/
    └── quinn-avery/
        ├── submission.md     # label, any text entry, link, media link or discussion posts, and comments
        └── lab1.ipynb        # submitted files, under their own names
```

Grading runs through Feedback files, one per student (or group), next to the submissions. `canvas feedback` starts a blank one per submission from the rubric; fill in the score, each criterion's points and comments, and the overall feedback:

```markdown
---
assignment: Lab 1: Exploring Data
student: Quinn, Avery
canvas_user_id: 11
score: 17.5
---

# Quinn, Avery                  <- anything before the first ## heading is not uploaded

## Code runs (10/10)            <- rubric points and comments for this criterion

Runs cleanly.

## Interpretation (7.5/10)

Say what the spread means.

## Overall Feedback             <- one submission comment, with any sections after it

Solid first lab.
```

`canvas upload` checks every Feedback file against the rubric (each criterion present once, points in range, the score equal to their sum) and uploads nothing if any file has a problem, listing them all. Grades go up as Drafts: the assignment is set to post grades manually, so students see nothing, comments included, until you Release. Running it again only sends what changed, and a change to a grade students can already see asks for its own confirmation. An edited Overall Feedback goes up as a new comment and the earlier one stays; the preview says so, and you can delete the old one in SpeedGrader before you Release. A `grading-summary.md` or any other file outside `feedback/` is never uploaded.

```bash
canvas feedback bana4080-001 "Lab 1"           # blank Feedback files; never replaces an existing one
canvas upload bana4080-001 "Lab 1" --dry-run    # each score and comment, uploads nothing
canvas upload bana4080-001 "Lab 1"              # Draft grades, after you confirm
canvas release-grades bana4080-001 "Lab 1"      # every student sees their grade, after you confirm
```

A quiz has no rubric: its Hand-graded questions (essays, file uploads) each get a score and a comment. On a quiz, `canvas feedback` writes a section per Hand-graded question instead of rubric criteria, with any score Canvas already holds (a TA's, say). Lines listing a Grading guide's criteria are optional and must add up to the question's score. Notes for Brad are never uploaded:

```
## Question 16: Feature correlation (5/6)

- Quantitative evidence: 2/2
- Business communication: 1/2
- Actionable recommendation: 2/2

Existing score: 6
Use: existing                <- or draft, to replace the existing score

### Comment to student

...

### Notes for Brad

...
```

`Use:` appears only where Canvas held a score when the file was written, and keeps that score unless you change it to `draft`. A section without it replaces whatever Canvas holds, such as an earlier upload. `canvas upload` sends each changed question's score and comment to the student's quiz submission. It leaves alone a question that keeps its existing score, a question whose section you deleted, and one that already matches Canvas. A section with no score is refused. As with assignments, the quiz is switched to manual posting first, and the dry run says so.

`canvas matches` compares every student's essay answers with every other student's across an Offering, from the downloaded `quiz-answers.md` files. It writes the pairs whose wording overlaps to `matches.md` in each Course's assignment folder, and prints counts only:

```bash
canvas matches bana4080 "Final Project Quiz"                   # --threshold 0.5 by default
```

`canvas notebooks` runs the Notebook check on one Course's downloaded notebook uploads, without running any notebook. It finds notebooks by their contents (a file uploaded without `.ipynb` still counts), lists who did not submit, who uploaded no file and who uploaded something that isn't a notebook, and gives each notebook's code cells, cells never run, places run out of order, error outputs, headings and question labels, with flags on clear problems. The report goes to `notebooks.md` in the assignment folder; only counts are printed. The `check-notebooks` skill turns it into a review with proposed deductions for you to decide.

```bash
canvas notebooks bana4080-001 "Final Project Quiz" --questions 1-36   # flags notebooks labeling under half of questions 1-36
canvas notebooks bana4080-001 "Final Project Quiz" --json             # the same facts as JSON
```

To write to one student without touching their grade, put the message in a file and use `canvas comment`. It shows the student, the assignment and the whole message, and asks first. On an assignment whose grades wait for a Release, Canvas holds the comment until then; otherwise the student sees it at once.

```bash
canvas comment bana4080-001 "Lab 1" "Quinn" message.md --dry-run   # STUDENT is part of a name or a Canvas user id
```

Add `--yes` to `upload`, `release-grades` or `comment` to skip the question once you have already confirmed it elsewhere, as the grading skill does after asking you in chat. With `--yes`, `upload` sends only Draft grades; a change to a grade students can already see is skipped and named, so it still needs your answer in a terminal.

```text
$CANVAS_DATA_DIR/26FS/bana4080-001-full/
├── gradebook.csv                 # canvas gradebook
└── lab-1-exploring-data/
    ├── submissions.md
    ├── submissions/
    ├── grading-summary.md        # your private notes; never uploaded
    └── feedback/
        └── quinn-avery.md        # one Feedback file per student or group
```

In Claude Code, `/grade-assignment bana4080-001 "Lab 1"` runs the whole process in one session: it finds the assignment and its rubric, downloads the submissions, writes a Draft grade into every Feedback file and a Grading summary, then stops for your review. After you've read and edited the files, it uploads the Draft grades and Releases them, asking you in chat before each step. It runs only when you type it. Using Claude on real student work depends on UC policy on AI tools and student data, so the skill asks you to confirm a Course is cleared before it reads any submission (a Sandbox needs no check).

The plugin's `brads-voice` skill keeps student-facing text in Brad's voice and strips the habits that make writing read as AI-generated. Claude loads it on its own whenever it drafts a comment, Overall Feedback, an announcement or a message to a student; you can also type `/brads-voice` to rework a draft. Both skills load on their own in any Claude Code session started in this repo, through links in `.claude/skills/`; install the plugin to use them from other repos. It shows you the whole text, via `--dry-run`, before anything goes to Canvas.

Gradebooks download as CSV, one per Course (an Offering gives one per section). Scores from outside Canvas upload from a CSV with `login_id` and `score` columns; a row that matches no student stops the whole upload, and the grades stay Drafts until Released:

```bash
canvas gradebook bana4080                                      # every section's gradebook.csv
canvas upload-scores bana4080-001 "Participation" scores.csv   # add --dry-run to check first
```

Pages and quizzes are Pushed from a Course repo, the master copy, into a Course or every Course in an Offering. Each lands as a Draft, matched to the existing item by its title (a leading `# heading`, or a Quarto `title:`), so pushing again updates it instead of making a duplicate. Markdown and Quarto keep their headings, lists, links, tables, callouts and highlighted code; Quarto code is shown, never run. Local images are copied once into a hidden `connector-images` folder in the Course's files. A Push never sets or changes due dates.

```bash
canvas push bana4080 book/module-06-overview.qmd --dry-run      # what would be created or updated where
canvas push bana4080 book/module-06-overview.qmd                # Draft page in every section
canvas push bana4080 book/module-06-overview.qmd --rename-from "Module 6"   # after changing its title
canvas push bana4080 assignments/quizzes/week-06-quiz.md        # Draft Classic Quiz, with its Answer key
canvas release bana4080 book/module-06-overview.qmd             # students see it, after you confirm
```

A push record per Course, `$CANVAS_DATA_DIR/<term>/<course>/pushed.json`, holds what was last pushed. If someone edited the item in Canvas since then, or an item with that title was never pushed from here, the Push stops and shows the differences; bring the edit into the repo, or rerun with `--force` to overwrite it. Updating a page students can already see asks for its own confirmation; a Released quiz is refused, so turn it back into a Draft in Canvas first.

A quiz file is a `# ` title, a header whose `**Points:**`, `**Time limit:**` and `**Attempts:**` lines set the quiz's settings, then questions headed `**Question 1** — *Multiple Choice*` (also True/False, Multiple Select, Fill in the Blank, Numeric, Essay and Match Each). Its Answer key, never committed, lives at `instructor/answer-keys/<quiz name>-key.md` in the Course repo (or pass `--key`) and mirrors the quiz, marking each correct answer with ✅:

```markdown
**Question 2** — *Multiple Choice*

- Assigns a value — confuses = with ==       <- notes after " — " are ignored
- ✅ Compares two values

**Question 4** — *Fill in the Blank*

- ✅ language                                 <- one line per accepted answer
- ✅ foreign language

**Question 5** — *Numeric*

- ✅ 3.5 ± 0.1

**Question 6** — *Match Each*                 <- the quiz lists 1. 2. items and A. B. options

- ✅ 1 → A
- ✅ 2 → C
```

The Push refuses a quiz whose Answer key is missing or doesn't match it, listing every problem: a question missing, a different type, an option not in the quiz, no correct answer marked, a Multiple Select whose `(2 correct)` count disagrees with its ✅ marks, or question text repeated in the key that isn't in the quiz.

## Development

```bash
uv sync
uv run pytest     # never contacts Canvas: tests use saved responses in tests/fixtures/canvas/
uv run mypy
```

Live tests run the same commands against real Canvas, in a Sandbox only. They are skipped unless you name the Sandbox, stop before sending anything if that Course is not a Sandbox or has any student, and delete what they create:

```bash
CANVAS_LIVE_SANDBOX=boehmkbcs-sandbox-001 uv run pytest tests/test_live.py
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
