<p align="center">
  <img src="docs/images/canvassistant-banner.svg" alt="Canvassistant, Brad's Virtual TA: a team of TAs that publish, collect, screen and reply, so students hear back sooner" width="960">
</p>

![Status: prototype](https://img.shields.io/badge/status-prototype-orange)

Every Term I teach several UC courses, each split into sections. Keeping them all running in Canvas used to mean the same clicks over and over: posting each announcement to every section, rebuilding pages and quizzes, downloading submissions one student at a time, and finding out about a missed requirement only when I graded it, days later.

Canvassistant is the team of TAs I wish I had for all of that. It's a `canvas` command that works on one Course or a whole Offering at once, plus a few Claude Code skills that read what students hand in. The point is the students: their work gets looked at sooner, and they hear back while there's still time to fix things. (The repo and package are `brads-canvas-connector`.)

## What the TAs handle

- **Publish**: pages and quizzes pushed from a Course repo, and announcements posted or scheduled, to every section at once
- **Collect**: every student's latest submission, comments and quiz answers, downloaded in one go and again for late work
- **Screen**: submissions checked right away for missed requirements, like a missing file, a notebook that was never run, or questions it never labels, plus essay answers whose wording overlaps
- **Watch**: a morning Digest of what came in overnight across every Course (inbox, discussions, submission comments, tomorrow's announcements, roster changes), sorted into what needs me and what the TA can take
- **Reply**: a note to each student who needs one, written in my voice, so they hear what's missing before the grade
- **Grade**: a first pass against the rubric or Grading guide, with Draft scores and notes for me
- **Keep records**: rosters, groups, rubrics, assignments and gradebooks

## I still make the calls

The TAs do the legwork and I decide. Nothing goes to a student until I've seen it and said yes: every command that writes to Canvas shows a preview first, and grades stay Drafts until I Release them. The grading skill works like a TA's first pass. It drafts a score and a comment and flags what's worth a second look, such as a thin answer or a disagreement with the human TA. I read it, change what I disagree with, and decide every grade.

## Getting set up

```bash
uv tool install git+https://github.com/bradleyboehmke/brads-canvas-connector
```

In Claude Code, add the plugin with the skills:

```text
/plugin marketplace add bradleyboehmke/brads-canvas-connector
/plugin install canvas-connector@brads-canvas-connector
```

Set `CANVAS_API_TOKEN` and `CANVAS_BASE_URL` for your Canvas account, and `CANVAS_DATA_DIR` for the Student data folder. That folder must sit outside every git repository, since student work never goes in a repo ([ADR 0001](docs/adr/0001-student-data-outside-repos.md)); the connector refuses one inside a repo.

In a cloud environment where a network secret adds the Canvas token to requests (a Scheduled run), set `CANVAS_AUTH=proxy` and `CANVAS_BASE_URL` instead of `CANVAS_API_TOKEN` ([ADR 0006](docs/adr/0006-canvas-token-as-a-network-secret.md)).

Courses are named by number and section (`bana4080-001`), Offerings by number alone (`bana4080`), and Sandboxes by title. Commands use the latest Term with a published Course unless you pass `--term 27SS`.

## A Term with Canvassistant

### Before the Term: publish the Course

Pages and quizzes live in a Course repo, the master copy ([ADR 0002](docs/adr/0002-course-repos-are-master-copy.md)), and get pushed into every section as Drafts.

```bash
canvas courses --term 27SS                                     # next Term's Courses, published or not
canvas push bana4080 book/module-06-overview.qmd --dry-run      # what would be created or updated where
canvas push bana4080 book/module-06-overview.qmd                # Draft page in every section
canvas push bana4080 assignments/quizzes/week-06-quiz.md        # Draft Classic Quiz, checked against its Answer key
canvas release bana4080 book/module-06-overview.qmd             # students see it, after you confirm
```

A Push matches the existing item by title, so pushing again updates it. Markdown and Quarto keep headings, lists, links, tables, callouts and highlighted code; Quarto code is shown, never run. A Push never touches due dates. If someone edited the item in Canvas since the last Push, it stops and shows the differences (`--force` overwrites).

<details>
<summary>Push records, renames and the quiz format</summary>

Each Course keeps a push record at `$CANVAS_DATA_DIR/<term>/<course>/pushed.json`. After changing a page's title, pass `--rename-from "Old title"`. Updating a page students can already see asks for its own confirmation; a Released quiz is refused, so turn it back into a Draft in Canvas first. Local images are copied once into a hidden `connector-images` folder.

A quiz file is a `# ` title, a header whose `**Points:**`, `**Time limit:**` and `**Attempts:**` lines set the quiz's settings, then questions headed `**Question 1** — *Multiple Choice*` (also True/False, Multiple Select, Fill in the Blank, Numeric, Essay and Match Each). Its Answer key, never committed, lives at `instructor/answer-keys/<quiz name>-key.md` in the Course repo (or pass `--key`) and marks each correct answer with ✅:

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

The Push refuses a quiz whose key is missing or doesn't match, and lists every problem.

</details>

### Every week: talk to the class

```bash
canvas announce bana4080 --title "Exam 2 moved" --message "Exam 2 is now **Friday**."
canvas announce bana4080-001 --file week5.md --at "2026-12-15 09:00"   # scheduled, in local time
canvas assignments bana4080-001                                         # what's due, points, rubric flags
canvas roster bana4080-001                                              # also: rubric, groups; --json on any
```

Each announcement shows the text, the Courses and how many students will see it, then waits for your yes. `brads-voice` keeps the wording sounding like me.

### Every morning: see what came in

```bash
canvas digest                       # since the last run: inbox, new discussion posts (graded ones as a count), unanswered Open Forum posts,
                                    # submission comments, tomorrow's announcements, roster changes
canvas digest --since 3d --course bana4080-001   # a partial look; doesn't move the "last run" time
canvas digest clear 5551234         # take an Open Forum post off the unanswered list without replying
```

The report goes to `course-desk/digest/<date>.md` in my own Canvas files (never a Course's), with a copy in `$CANVAS_DATA_DIR/digest/` when that's set, so it can run where there's no local folder. Nothing is marked read. `/digest` runs it and sorts each item into what needs me, what the TA can take, and FYI, with draft replies in my voice. The Digest keeps a small memory file in the same folder, so a skipped weekend isn't missed.

### Every Monday: the week ahead

```bash
canvas week                         # Monday to Sunday across every active Course, grouped by Offering
canvas week --week 2027-01-20       # another week (a partial run, saved under its own name)
canvas todo add "Place unassigned students in teams" --date 2027-02-08 --course bana4080   # one note per Course
canvas todo list                    # To-dos not done yet
canvas todo done 5                  # marks it done in every Course it was made for
```

The Week ahead lists what needs a fix (items due but hidden from students, due dates or titles that differ between sections, weeks with no announcement, Courses that couldn't be read), the grading backlog (needs grading or not yet Released, past due only), what's due and which announcements post, peer reviews still owed, last week's missing work and anyone missing two or more this term, unanswered Open Forum posts and unread messages over two days old, and my To-dos. When both sections match, a line says "both". It changes nothing in Canvas and goes to `course-desk/week/<Monday>.md`, plus a copy in `$CANVAS_DATA_DIR/week/`. To-dos are Canvas planner notes, which students never see. `/week` runs it and writes a triage: top priorities, what the TA can take, and draft weekly overviews in my voice for any announcement gaps.

### After a homework due date: the Upload check

```bash
canvas upload-check                    # preview: every past-due homework quiz with unscored notebook uploads
canvas upload-check --apply            # write the scores and the wrong-file comments
canvas upload-check --quiz "Week 2" --course bana4080   # one quiz, one Offering (a partial run)
```

The Upload check scores each quiz's notebook upload question: a file that opens as a notebook with at least one code cell earns the points, a wrong file gets a zero and a comment in my voice asking for the .ipynb within the 7-day Fix window, and no file gets a zero. A notebook sent as a reply inside the window earns the point on the next run. When the window closes with no reply, the zero stands and the report lists it for a week. A quiz with only per-section due dates is checked once the latest section date has passed. A notebook whose Part B homework questions (the 📝 challenges) aren't filled in (a code cell with a `____` blank left or only comments) and notebooks identical to another student's are held for me with no score. It never changes a question that already has a score, previews unless given `--apply`, saves its report to `course-desk/upload-check/`, and logs applied runs in each Course's change log. `/upload-check` runs the preview, shows me the plan and every comment, and applies on my yes.

### Before I'm up: Scheduled runs

The Digest, the Week ahead and the Upload check preview also run on a cloud schedule (Eastern time), each saving its report and triage to `course-desk/` and writing nothing to a Course. I follow up later, in the run's session or locally, and every write still waits for my yes.

| Cloud prompt | Cron (`CRON_TZ=America/New_York`) |
|---|---|
| `/week Scheduled run` | `0 5 * * 1` (Monday 5:00) |
| `/digest Scheduled run` | `30 5 * * *` (daily 5:30) |
| `/upload-check Scheduled run` | `15 6 * * 1` (Monday 6:15) |

The cloud environment allows only package managers, the Canvas host and Canvas's file hosts (`*.inscloudgate.net`, where uploads go, and `*.canvas-user-content.com`, where downloads come from), keeps the Canvas token in a network secret for that host, and sets `CANVAS_AUTH=proxy` and `CANVAS_BASE_URL` with no `CANVAS_DATA_DIR` ([ADR 0006](docs/adr/0006-canvas-token-as-a-network-secret.md)). Its setup script installs `uv` and runs `uv sync`. A failed run saves a `-failed.md` note beside the reports when Canvas can still be reached; otherwise the run history is the only record.

### After a due date: collect the work

```bash
canvas download bana4080-001 "Lab 1"   # run again any time to pick up late submissions
```

```text
$CANVAS_DATA_DIR/26FS/bana4080-001-full/lab-1-exploring-data/
├── submissions.md            # who submitted when, late or not, and who is missing
├── submissions/
│   └── quinn-avery/
│       ├── submission.md     # text entry, links, comments
│       ├── quiz-answers.md   # quizzes: every answer as text, with its score
│       └── lab1.ipynb        # submitted files, under their own names
├── grading-summary.md        # private notes; never uploaded
└── feedback/
    └── quinn-avery.md        # one Feedback file per student or group
```

### Right after: screen and reply

Canvassistant screens the work as soon as it's downloaded, so a student who missed something hears about it while they can still fix it.

```bash
canvas notebooks bana4080-001 "Final Project Quiz" --questions 1-36    # notebooks never run, out of order, unlabeled, or missing; nothing is executed
canvas matches bana4080 "Final Project Quiz"                          # essay answers with overlapping wording, across every section
```

`/check-notebooks` reads the flagged notebooks and writes a review with proposed deductions for me to decide. When a student needs to hear from me, `canvas comment` sends one note to them on their submission, after showing me the whole message. `brads-voice` keeps it sounding like me. One catch: `canvas upload` switches an assignment to manual posting, and from then on Canvas holds comments until the Release. Before that, the student sees the comment right away.

```bash
canvas comment bana4080-001 "Lab 1" "Quinn" message.md --dry-run   # STUDENT is part of a name or a Canvas user id
```

### Grading: a first pass, then mine

```text
/grade-assignment bana4080-001 "Lab 1"
```

The skill confirms the Course is cleared under UC policy on AI tools, downloads the work, writes a Draft grade and comment into every Feedback file plus a Grading summary, and stops. Then I go through the files and decide. To grade by hand instead, `canvas feedback bana4080-001 "Lab 1"` writes a blank Feedback file per student.

A quiz's Predictions question, where students upload predicted probabilities for a hidden test set, is scored by ROC AUC and curved across the Offering (ADR 0004):

```bash
canvas predictions bana4080-001 "Final Project Quiz" --question 37 --labels path/to/labels.csv   # AUC, status and Format penalty into each Feedback file, plus q37-predictions.md
canvas curve bana4080 "Final Project Quiz" --question 37 --labels path/to/labels.csv --cutoff 0.8 --dry-run  # one curve for every Course; without --dry-run, scores into the headings and the curve into each Grading summary
```

Give a Course instead of the Offering to curve it on its own. With `--cutoff`, an AUC at or above it scores at least 25 before the Format penalty. With `--no-penalty`, the Format penalty is waived: each file's penalty stays recorded, but no points come off.

<details>
<summary>The Feedback file format</summary>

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

A quiz has no rubric, so each Hand-graded question gets its own section, with any score Canvas already holds (a TA's, say):

```
## Question 16: Feature correlation (5/6)

- Quantitative evidence: 2/2          <- optional Grading guide criteria; must add up
- Business communication: 1/2
- Actionable recommendation: 2/2

Existing score: 6
Use: existing                <- or draft, to replace the existing score

### Comment to student

...

### Notes for Brad             <- never uploaded

...
```

To take points off the quiz's total, such as a notebook deduction, end the file with a Fudge points section. It sets SpeedGrader's Fudge Points box, replacing what's there; leave the section out to keep Canvas's value. A 0-point question, like a notebook upload, can take a `(0/0)` section just to carry the comment that explains it:

```
## Question 38: Notebook upload (0/0)

### Comment to student

...

## Fudge points: -3
```

</details>

### Handing it back

```bash
canvas upload bana4080-001 "Lab 1" --dry-run    # every score and comment, sends nothing
canvas upload bana4080-001 "Lab 1"              # Draft grades, after you confirm
canvas release-grades bana4080-001 "Lab 1"      # students see their grades, after you confirm; names any it would leave hidden and reports who can see theirs afterward
```

`upload` checks every Feedback file first and sends nothing if any has a problem. Grades go up as Drafts, and running it again sends only what changed. A change to a grade students can already see needs its own confirmation, even with `--yes`. An edited Overall Feedback goes up as a new comment; delete the old one in SpeedGrader before you Release if you like.

### End of Term

```bash
canvas gradebook bana4080                                      # one gradebook.csv per section
canvas upload-scores bana4080-001 "Participation" scores.csv   # login_id and score columns; --dry-run first
```

A score must fall between 0 and the assignment's points. A 0-point assignment is extra credit, so it takes any score of 0 or more.

## For developers

```bash
uv sync
uv run pytest     # never contacts Canvas: saved responses in tests/fixtures/canvas/
uv run mypy
CANVAS_LIVE_SANDBOX=boehmkbcs-sandbox-001 uv run pytest tests/test_live.py   # live, Sandbox only, cleans up after itself
```

[GLOSSARY.md](GLOSSARY.md) has the vocabulary, [docs/adr/](docs/adr/) the decisions, and [issue #1](https://github.com/bradleyboehmke/brads-canvas-connector/issues/1) the v1 spec. This is a personal project; suggestions and bugs go in [Issues](https://github.com/bradleyboehmke/brads-canvas-connector/issues).
