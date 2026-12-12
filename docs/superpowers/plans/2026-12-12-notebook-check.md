# Notebook check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `canvas notebooks <course> <assignment>` reports the mechanical facts about every downloaded notebook of an assignment, and a `check-notebooks` skill turns that report into a review of clear failures with proposed deductions for Brad.

**Architecture:** A new module `notebooks.py` (beside `matches.py`) reads the folders `canvas download` saved, with no Canvas writes and no submission requests; `cli.py` wires it like `matches`. The skill in `skills/check-notebooks/` runs the command and has subagents read only flagged notebooks.

**Tech Stack:** Python 3, click, stdlib `json`/`re`; pytest with `CliRunner` over `FakeCanvas` and a temp Student data folder.

**Spec:** `docs/superpowers/specs/2026-12-12-notebook-check-design.md`

## Global Constraints

- Never execute a notebook; read the saved JSON only.
- No student information in the repo, commits or PR; test fixtures use the existing fake students (Quinn, Avery; Ellis, Jordan; Moss, Riley).
- The command writes only `notebooks.md` in the assignment folder under `$CANVAS_DATA_DIR`; it prints counts and the report path, never student names.
- A file is a notebook when its contents parse as JSON with a `cells` list and an `nbformat` key, whatever its name.
- Files whose names start with `comment-` are comment attachments: never the student's notebook, but a notebook among them is reported.
- Canvas's test student ("Student, Test") is left out of the missing list.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A notebook uploaded without the `.ipynb` extension is found and flagged only for its name (Task 1 test `test_a_notebook_without_the_ipynb_extension_is_found`).
2. A file that is JSON but not a notebook (e.g. `predictions.json`), or a binary file (PDF), is "not a notebook file", not a crash (Task 1 test `test_files_that_are_not_notebooks_are_listed_not_counted`).
3. A notebook with cells whose `source` is a string instead of a list of lines, and outputs with no `execution_count`, reads correctly (Task 2 test `test_source_as_a_string_and_missing_counts_are_read`).
4. Truncated or invalid JSON in a `.ipynb` file is reported as unreadable, and the rest of the class is still checked (Task 2 test `test_an_unreadable_notebook_is_reported_and_the_rest_still_checked`).
5. Running before `canvas download` gives the same hint `matches` gives (Task 1 test `test_notebooks_needs_a_download_first`).

---

### Task 1: The command, finding notebooks, and who has none

**Files:**
- Create: `src/canvas_connector/notebooks.py`
- Modify: `src/canvas_connector/cli.py` (new `notebooks` command after `matches`)
- Test: `tests/test_notebooks.py`

**Interfaces:**
- Produces, in `notebooks.py`:
  - `REPORT_FILE = "notebooks.md"`
  - `is_notebook(path: Path) -> bool`
  - `@dataclass(frozen=True) class StudentNotebooks: student: str; folder: str; notebooks: tuple[NotebookFacts, ...]; other_files: tuple[str, ...]; comment_notebooks: tuple[str, ...]; flags: tuple[str, ...]` (Task 1 defines `NotebookFacts` with just `file: str` and `ipynb_name: bool`; Task 2 adds fields)
  - `read_student(folder: Path, questions: range | None) -> StudentNotebooks` (student name = the first `# ` heading of the folder's `submission.md`; other files = everything except `submission.md`, `quiz-answers.md`, `comment-*` and notebooks)
  - `missing_students(summary: Path) -> list[str]` (the bullet names under `## Missing` in `submissions.md`, text before ` (Canvas user id`, without `Student, Test`)
  - `report(students: list[StudentNotebooks], missing: list[str], assignment: str, course: str) -> str`
- CLI: `canvas notebooks COURSE ASSIGNMENT [--term TERM] [--questions RANGE] [--json]` (Task 1 adds the first three arguments; `--questions` and `--json` come in Task 2 and 3).

Test setup: a fixture like `test_quiz_grading.py`'s `fake` (copy it; tests are not a package): quiz 5005 with Avery and Jordan submitted and Riley not; run `canvas download bana4080-002 "Final Project Quiz"`, then write files into `data_dir/26FS/bana4080-002-full/final-project-quiz/submissions/<slug>/`. A helper `notebook(*cells) -> str` returns notebook JSON; `code(source, count, *outputs)` and `md(source)` build cells.

- [ ] **Step 1: Write the failing tests**

```python
def test_notebooks_reports_who_has_a_notebook_and_who_has_none_and_prints_counts_only(...):
    # avery: question-64-quinn_avery_final_project.ipynb (one md cell, one run code cell)
    # jordan: only question-63-predictions.csv
    result = run(fake, data_dir, "notebooks", "bana4080-002", "Final Project Quiz")
    assert result.exit_code == 0, result.output
    assert fake.writes() == []
    report = (assignment_dir / "notebooks.md").read_text()
    assert "question-64-quinn_avery_final_project.ipynb" in report
    assert "Ellis, Jordan" in report.split("## Not a notebook file")[1].split("\n## ")[0]
    assert "question-63-predictions.csv" in report
    assert "Moss, Riley" in report.split("## Did not submit")[1].split("\n## ")[0]
    for name in ("Quinn", "Ellis", "Moss"):
        assert name not in result.stdout
    assert "Checked 2 submissions: 1 with a notebook, 1 with no notebook file, 1 did not submit." in result.stdout

def test_a_notebook_without_the_ipynb_extension_is_found(...):
    # avery: "question-64-BANA Final" holding notebook JSON
    # row for Avery lists the file and the flag "not an .ipynb name"

def test_files_that_are_not_notebooks_are_listed_not_counted(...):
    # avery: data.json ({"a": 1}) and export.pdf (b"%PDF-1.4\x00\xff"); no crash, Avery under "Not a notebook file" with both names

def test_a_notebook_attached_to_a_comment_is_reported_but_not_the_submission(...):
    # jordan: comment-quinn_final.ipynb only -> under "Not a notebook file" with note "notebook attached to a comment: comment-quinn_final.ipynb"

def test_a_submission_with_no_files_is_listed_as_no_upload(...):
    # jordan's folder has only submission.md and quiz-answers.md -> section "## No file uploaded"

def test_notebooks_needs_a_download_first(...):
    # no download -> exit != 0, "Run `canvas download bana4080-002 5005` first." in output
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_notebooks.py -v`
Expected: FAIL, "No such command 'notebooks'".

- [ ] **Step 3: Implement `notebooks.py` (Task 1 interfaces) and the `notebooks` command in `cli.py`**

The command mirrors `matches` (resolve Course, `find_assignment`, `assignment_folder`, same "no downloaded submissions" error) but takes one Course; it reads every folder under `submissions/` and `submissions.md`. Report sections, in order: header with counts, `## Did not submit`, `## No file uploaded`, `## Not a notebook file` (student, files, comment-notebook note), `## Notebooks` (one table row per notebook: student, file, flags). The stdout line is exactly: `Checked {n} submissions: {a} with a notebook, {b} with no notebook file, {c} did not submit.` (use the repo's `plural` helper only if it produces this text) then `Wrote {path}`. "No notebook file" counts both no-upload and not-a-notebook students.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_notebooks.py -v`
Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add src/canvas_connector/notebooks.py src/canvas_connector/cli.py tests/test_notebooks.py
git commit -m "feat: list who uploaded a notebook and who didn't (canvas notebooks)"
```

### Task 2: Per-notebook facts and automatic flags

**Files:**
- Modify: `src/canvas_connector/notebooks.py`, `src/canvas_connector/cli.py`
- Test: `tests/test_notebooks.py`

**Interfaces:**
- Consumes: Task 1's `read_student`, `report`, `NotebookFacts`.
- Produces: `NotebookFacts` gains `readable: bool; code_cells: int; unrun: int; order_breaks: int; errors: tuple[str, ...]; markdown_cells: int; headings: tuple[str, ...]; labels: frozenset[int]`. Constants: `UNRUN_COUNT = 3`, `UNRUN_SHARE = 0.10`, `MIN_HEADINGS = 3`, `LABEL_SHARE = 0.5`. CLI option `--questions` takes `"1-36"` and passes `range(1, 37)`.

Definitions the tests pin:
- **unrun**: a code cell with non-blank source, `execution_count` null, and no outputs.
- **order_breaks**: the number of places where a code cell's `execution_count` is not greater than the previous non-null count.
- **errors**: `ename` of each output with `output_type == "error"`, in order.
- **headings**: markdown lines starting with 1-6 `#` then a space, as written (stripped).
- **labels**: integers from `Question\s*(\d+)` or `\bQ\s*(\d+)\b` (case-insensitive) in markdown cells and in code-cell lines starting with `#`.
- **flags** (exact text): `"no notebook"`, `"not an .ipynb name"`, `"unreadable"`, `"{k} error outputs ({names})"`, `"{k} code cells never run"` (when `k >= UNRUN_COUNT` or `k / code_cells > UNRUN_SHARE`), `"run out of order in {k} places"` (when `k > 1`), `"{k} headings"` (when `k < MIN_HEADINGS`), `"labels for {k} of {n} questions"` (only with `--questions`, when `k / n < LABEL_SHARE`).

- [ ] **Step 1: Write the failing tests**

```python
def test_each_notebooks_facts_and_flags_are_in_its_row(...):
    # avery notebook: headings "# Part 1", "## Question 1: Churn", "# Part 2"; code cells counts 1,2,None(no outputs, source "x=1"),
    #   None,None (both unrun), 5 with an error output ename "NameError", then 3 (order break), 4 ... arrange exactly 2 order breaks
    # row contains "1 error outputs (NameError)", "3 code cells never run", "run out of order in 2 places"
    # and does not contain "headings" flag (3 headings)

def test_a_tidy_notebook_has_no_flags(...):
    # 3 headings, counts 1..4, no errors -> row flags column "none"

def test_questions_range_flags_missing_labels(...):
    # labels Q1, Question 2 only; run with "--questions", "1-10" -> "labels for 2 of 10 questions"
    # same notebook without --questions -> no labels flag

def test_source_as_a_string_and_missing_counts_are_read(...):
    # cells with "source": "## Question 1\ntext" (string) and an output without execution_count -> heading found, no crash

def test_an_unreadable_notebook_is_reported_and_the_rest_still_checked(...):
    # avery: broken.ipynb with '{"cells": [' ; jordan: tidy notebook
    # avery row flag "unreadable"; jordan row present; exit 0
```

Note: `broken.ipynb` fails the content test, so a `.ipynb` name that doesn't parse is still treated as a notebook file with `readable=False` (the exception to "content decides"), so the student isn't reported as having no notebook.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_notebooks.py -v`
Expected: the 5 new tests FAIL.

- [ ] **Step 3: Implement the facts, flags, `--questions`, and the report columns** (file, code cells, never run, order breaks, errors, headings count, labels count, flags), plus a `### <student>` outline per flagged notebook listing its headings, so a reader sees structure without opening the file.

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/canvas_connector/notebooks.py src/canvas_connector/cli.py tests/test_notebooks.py
git commit -m "feat: report each notebook's errors, unrun cells, order and structure, with flags"
```

### Task 3: `--json` for the skill

**Files:** Modify `src/canvas_connector/cli.py`, `src/canvas_connector/notebooks.py`; Test `tests/test_notebooks.py`

**Interfaces:**
- Produces: `--json` (the repo's `json_option`) prints `{"assignment": str, "course": str, "did_not_submit": [str], "students": [{"student", "folder", "flags": [...], "other_files": [...], "comment_notebooks": [...], "notebooks": [{"file", "readable", "code_cells", "unrun", "order_breaks", "errors", "markdown_cells", "headings", "labels"}]}]}` to stdout, still writes `notebooks.md`, and prints nothing else. `labels` is a sorted list.

- [ ] **Step 1: Write the failing test** `test_json_prints_the_facts_for_the_skill`: parse stdout with `json.loads`; assert Avery's notebook `errors == ["NameError"]`, `labels == [1, 2]`, Riley in `did_not_submit`, and `notebooks.md` exists.
- [ ] **Step 2: Run it to verify it fails** (`uv run pytest tests/test_notebooks.py::test_json_prints_the_facts_for_the_skill -v`; FAIL, no such option).
- [ ] **Step 3: Implement** with `dataclasses.asdict` plus list conversion for tuples and the frozenset.
- [ ] **Step 4: Run all tests** (`uv run pytest -q`; all pass).
- [ ] **Step 5: Commit** `feat: print notebook facts as JSON`.

### Task 4: The `check-notebooks` skill, glossary and README

**Files:**
- Create: `skills/check-notebooks/SKILL.md`
- Modify: `tests/test_plugin.py`, `GLOSSARY.md`, `README.md`

**Interfaces:** Consumes the CLI from Tasks 1-3. The skill's backticked `canvas ...` commands must use only real options (the existing parametrized plugin test checks every skill).

- [ ] **Step 1: Write the failing tests** in `tests/test_plugin.py`:

```python
def test_the_check_notebooks_skill_runs_only_when_typed_and_says_uc_policy() -> None:
    path = ROOT / "skills" / "check-notebooks" / "SKILL.md"
    meta = frontmatter(path)
    assert meta["name"] == "check-notebooks"
    assert meta["disable-model-invocation"] == "true"
    text = path.read_text()
    for step in ("UC policy", "canvas notebooks", "notebook-review.md", "never run"):
        assert step in text
```

- [ ] **Step 2: Run it to verify it fails.**
- [ ] **Step 3: Write `SKILL.md`** following the spec's seven skill steps and deduction bar (0 / 3 / 5 / 10, Brad decides each), in the grade-assignment skill's style: frontmatter (`name`, `description`, `disable-model-invocation: true`, `argument-hint: <course> <assignment>`), a UC policy section, ground rules (Student data stays in the assignment folder; notebooks are read, never run; nothing is uploaded), numbered steps each ending with a "Done when". Step 5 says how subagents read a notebook: render its cells to plain text in `grading-work/notebooks/<slug>.txt` under the assignment folder, read that, and record a verdict (meets the bar / minor issues / clearly fails) with evidence. Step 6 includes a sample of 5 unflagged notebooks.
- [ ] **Step 4: Add the glossary entry** under Grading:

```markdown
**Notebook check**:
Reading every student's uploaded notebook, without running it, for the assignment's minimal requirements (headers, executed cells, labeled questions, no errors), and listing who uploaded none. Clear failures go to Brad, who decides any deduction.
_Avoid_: Notebook grading, notebook audit
```

and a README section after the `canvas matches` one with the command, what it writes, and the `--questions`/`--json` options.
- [ ] **Step 5: Run all tests** (`uv run pytest -q`; all pass) and `uv run canvas notebooks --help` (shows the three options).
- [ ] **Step 6: Commit** `feat: add the check-notebooks skill`.

### Task 5: Real run (verification only, no commit)

- [ ] **Step 1:** `uv run canvas notebooks bana4080-001-full 23844924 --questions 1-36` and the same for `bana4080-002-full 23859078`. Expected: exit 0; 001 reports 74 checked, 2 did not submit (test student excluded), and the extension-less notebook found with only the name flag; 002 reports 40 checked.
- [ ] **Step 2:** Read both `notebooks.md` files and check the flag counts look plausible (not most of the class). If they don't, adjust the constants in `notebooks.py` with a test and commit that change before running the skill with Brad.
