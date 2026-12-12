# Curved AUC Question Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Score a quiz's predictions-upload question by ROC AUC against hidden labels, curve each Course's AUCs into points, and write both into the quiz's Feedback files, plus the skill and Grading guide section that drive it.

**Architecture:** A new `canvas_connector/predictions.py` holds the pure parts (read labels, validate a predictions CSV, AUC, curve, read and write the question's Feedback section). Two thin CLI commands, `canvas predictions` and `canvas curve`, wire it to a Course's downloaded files, as `canvas notebooks` does. The judgment work (recovering odd files, comments) is a new page of the grade-assignment skill. Upload is untouched: the curved section is an ordinary quiz Feedback section that `canvas upload` already reads.

**Tech Stack:** Python 3.12, click, stdlib `csv` (no pandas or scikit-learn: the AUC is computed by rank), pytest with the repo's `FakeCanvas`, mypy strict.

**Spec:** `docs/superpowers/specs/2026-12-12-curved-auc-question-design.md`

## Global Constraints

- No student name, file, AUC or score in any repo, commit, issue or PR (ADR 0001). Test data is invented.
- Tests never contact Canvas; they use `FakeCanvas` and a `tmp_path` Student data folder, as `tests/test_notebooks.py` does.
- Curve: `score = clip(25 + 5 × (AUC − avg) / (best − avg), 15, 30)`, then minus the file's format penalty, then floored at 15. Defaults `--base 25 --spread 5 --floor 15 --top 30 --unrecoverable 15`. `missing` scores 0.
- Scores are rounded to 4 decimals. The AUC line is written to 4 decimals too, but the curve uses the full AUC recomputed from the file, never the rounded line.
- Format penalty is 2 points once per file, however many problems it had. Filename differences never cost a penalty.
- Average and best come from every student with an AUC (`valid` and `recovered`). Each Course is curved on its own.
- Status values written to the `Status:` line: `valid`, `recovered`, `needs recovery`, `unrecoverable`, `missing`. The spec's "valid, format penalty" is `valid` with `Format penalty: 2`.
- `canvas predictions` never overwrites a section's heading score, `### Comment to student`, `### Notes for Brad`, or a `Status: unrecoverable` line. It never touches other sections or the fudge points section.
- Recovered files: `grading-work/q<N>-recovered/<student folder>.csv`. Report: `q<N>-predictions.md`. Both in the assignment folder.
- No em dash in any skill file (`tests/test_plugin.py`).

## Review Focus

1. **A file with a UTF-8 BOM or Windows line endings** (Excel's "CSV UTF-8" export): it should read as a normal CSV, not fall to `needs recovery`. Test in Task 1.
2. **A Feedback file with no Q37 section, a Q38 0/0 section and a fudge points section after it**: the new section goes after Q38 and before fudge points, and every other byte is unchanged. Test in Task 2.
3. **Re-running `canvas predictions` after Brad has edited the comment and `canvas curve` has scored the heading**: only the four result lines change. Test in Task 2.
4. **Re-running `canvas predictions` after a recovery file is added**: the student moves from `needs recovery` to `recovered` with `Format penalty: 2`, and the curve then includes them. Test in Task 3.
5. **The quiz's Feedback file after `canvas curve`** passes `read_quiz_feedback_file`, so `canvas upload` accepts it. Before the curve, the empty `(/30)` heading makes upload refuse, which is the intended guard. Test in Task 4.

---

### Task 1: Labels, predictions files and the AUC

**Files:**
- Create: `src/canvas_connector/predictions.py`
- Test: `tests/test_predictions.py`

**Interfaces:**
- Produces:
  - `read_labels(path: Path, column: str = "Status", positive: str = "Left") -> list[int]` (1 for positive, 0 otherwise, in file order). Raises `ValueError` for a missing column or a file with only one class.
  - `@dataclass(frozen=True) class ReadPredictions: values: list[float] | None; penalty: bool; problems: list[str]; notes: list[str]`. `values is None` means `needs recovery`, and `problems` says why.
  - `read_predictions(path: Path, rows: int) -> ReadPredictions`
  - `roc_auc(labels: Sequence[int], scores: Sequence[float]) -> float`
  - `is_ignored_or_outside_repo(path: Path) -> bool`

- [ ] **Step 1: Write the failing tests** in `tests/test_predictions.py`:
  - `test_auc_matches_known_values`: `roc_auc([0,0,1,1],[0.1,0.4,0.35,0.8]) == 0.75`; `roc_auc([0,1],[0.5,0.5]) == 0.5`; `roc_auc([0,0,1],[0.2,0.2,0.9]) == 1.0`; `roc_auc([1,1,0],[0.2,0.2,0.9]) == 0.0`.
  - `test_labels_read_left_as_one`: a `Status` CSV of `Current,Left,Current` gives `[0,1,0]`. A CSV of all `Current` raises `ValueError`.
  - `test_exact_format_reads_with_no_penalty`: `id,prediction` with ids 1..4 gives values in order, `penalty False`, no problems.
  - `test_column_name_case_is_not_a_penalty`: `ID,Prediction` gives `penalty False`.
  - `test_other_column_names_cost_the_penalty`: `customer,churn_prob` (two columns) gives `penalty True`, with a note naming both columns.
  - `test_id_plus_other_prediction_name_costs_the_penalty`: `id,churn` gives `penalty True`.
  - `test_one_column_is_read_in_order_with_penalty`: header `prediction` and 4 values gives `penalty True`.
  - `test_leftover_index_column_is_dropped_with_penalty`: `,id,prediction` (pandas' blank or `Unnamed: 0` first header) gives `penalty True`.
  - `test_zero_based_ids_cost_the_penalty`: ids 0..3 gives `penalty True`, with values in order.
  - `test_shuffled_ids_are_reordered_without_penalty`: ids 3,1,4,2 give values reordered by id, `penalty False`.
  - `test_problems_need_recovery`, each giving `values None` and a problem mentioning the cause: wrong row count ("rows"); a non-numeric value ("number"); a blank value ("missing"); a value 1.2 ("between 0 and 1"); three named columns that aren't index+id+prediction ("columns"); a non-CSV binary file, e.g. bytes `PK\x03\x04` ("CSV").
  - `test_bom_and_crlf_read_normally` (Review Focus 1): `﻿id,prediction\r\n1,0.2\r\n...` reads with no penalty.
  - `test_hard_labels_and_below_half_are_noted_not_changed`: all 0/1 values give the note `hard labels, not probabilities`, and values are unchanged. (The below-0.5 note is added where the AUC is known, in Task 3.)
  - `test_ignored_or_outside_repo`: a file under `tmp_path` with no `.git` gives True. A repo made with `git init` gives True for an ignored file and False for a tracked-able one. Use `subprocess.run(["git", ...])` in the test.

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_predictions.py -q`. Expected: fails with `ModuleNotFoundError: canvas_connector.predictions`.

- [ ] **Step 3: Implement the four functions in `src/canvas_connector/predictions.py`.**
  - Read with `open(path, encoding="utf-8-sig", newline="")` and `csv.reader`. A `UnicodeDecodeError` or `csv.Error` is the problem "not a readable CSV file".
  - `roc_auc` is the Mann-Whitney statistic with average ranks for ties: rank all scores ascending (ties share the mean rank), then `(sum of positive ranks − P(P+1)/2) / (P × N)`.
  - `is_ignored_or_outside_repo` walks the parents for `.git`. If there is none, True. Otherwise `git -C <repo> check-ignore -q <path>` returning 0 means True.
  - Module docstring: one paragraph on what a predictions question is, in the style of `quiz_grading.py`.

- [ ] **Step 4: Run the tests.** Run: `uv run pytest tests/test_predictions.py -q && uv run mypy`. Expected: all pass, and mypy reports no issues.

- [ ] **Step 5: Commit.** `git add src/canvas_connector/predictions.py tests/test_predictions.py && git commit -m "feat: read predictions files and labels, rank-based ROC AUC"`

### Task 2: The question's Feedback section

**Files:**
- Modify: `src/canvas_connector/predictions.py`
- Test: `tests/test_predictions.py`

**Interfaces:**
- Consumes: `QuizQuestion`, `QuestionNow`, `COMMENT_HEADING`, `NOTES_HEADING` from `quiz_grading`, and `split_header` from `grading`.
- Produces:
  - `@dataclass(frozen=True) class Result: status: str; auc: float | None; penalty: int; notes: list[str]` (`penalty` is 0 or 2).
  - `write_result(path: Path, question: QuizQuestion, result: Result, existing: QuestionNow | None) -> None`
  - `read_result(path: Path, question: QuizQuestion) -> Result | None` (None if the file has no section for the question)
  - `write_score(path: Path, question: QuizQuestion, score: float) -> None` (rewrites only the heading's earned points)

Section layout written by `write_result` when the section is new (numbers formatted with `:.4f`; the `Notes:` line is left out when there are no notes):

```
## Question 37: <question.name> (/30)

ROC AUC: 0.8358
Status: recovered
Format penalty: 2
Notes: pasted into one spreadsheet cell

### Comment to student

### Notes for Brad
```

With `existing.scored`, the lines `Existing score: <points:g>` and `Use: existing` follow the `Notes:` line, as `quiz_grading._blank` writes them. A section with no AUC has the line `ROC AUC:` with nothing after it.

- [ ] **Step 1: Write the failing tests:**
  - `test_new_section_goes_before_fudge_points_and_nothing_else_changes` (Review Focus 2): a file with a header, Q15, a Q38 `(0/0)` section and `## Fudge points: -3`. After `write_result`, the Q37 section sits between Q38 and fudge points, and the text before and after it is byte-identical to the original.
  - `test_new_section_goes_at_the_end_with_no_fudge_points`.
  - `test_rerun_rewrites_only_the_result_lines` (Review Focus 3): a section with heading `(27.1234/30)`, a comment and notes. `write_result` with a new AUC changes the `ROC AUC`, `Status`, `Format penalty` and `Notes` lines only; the heading, comment and notes are unchanged.
  - `test_unrecoverable_status_is_kept`: a section with `Status: unrecoverable` keeps it when `write_result` is given `needs recovery`.
  - `test_blank_canvas_feedback_section_is_filled`: the `(/30)` section `canvas feedback` writes (comment and notes headings only) gains the result lines and keeps its headings.
  - `test_existing_canvas_score_gets_use_existing`.
  - `test_read_result_round_trips` and `test_read_result_none_without_section`.
  - `test_write_score_sets_heading_to_four_decimals`: 27.123456 gives `(27.1235/30)`; 30.0 gives `(30/30)` (format with `round(score, 4)` and `:g`-style trimming: `f"{round(score,4):.4f}".rstrip("0").rstrip(".")`).

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_predictions.py -q`. Expected: fails, because the new names aren't defined.

- [ ] **Step 3: Implement `write_result`, `read_result` and `write_score`.** Work on lines, finding the section by a `## Question <N>:` prefix, and find the fudge section with `quiz_grading._FUDGE`. Do not rebuild the file from `split_sections`: that strips whitespace, and the bytes outside the section must not change.

- [ ] **Step 4: Run the tests.** Run: `uv run pytest tests/test_predictions.py -q && uv run mypy`. Expected: all pass.

- [ ] **Step 5: Commit.** `git commit -am "feat: write a predictions question's result into quiz Feedback files"`

### Task 3: `canvas predictions`

**Files:**
- Modify: `src/canvas_connector/predictions.py` (add `score_student`, `report`), `src/canvas_connector/cli.py`
- Test: `tests/test_predictions_command.py`

**Interfaces:**
- Consumes: everything from Tasks 1 and 2, plus `hand_graded_questions`, `quiz_attempts`, `feedback_folder`, `assignment_folder`, `student_data_folder` and `find_assignment`.
- Produces:
  - `score_student(folder: Path, recovered: Path | None, labels: list[int], question: int) -> Result` (`folder` is `submissions/<student>`).
  - `report(rows: list[tuple[str, Result]], assignment: str, course: str, question: int) -> str`
  - CLI: `canvas predictions COURSE ASSIGNMENT --question N --labels PATH [--label-column Status] [--positive Left] [--term]`

Rules for `score_student`:
- A recovered file wins: status `recovered`, penalty 2, notes from the read.
- No `question-N-*` file: `missing`.
- One `.csv` among the uploads: read it; the status is `valid` and the penalty is 2 if the read says so.
- No CSV: `needs recovery`, with the note `uploaded <ext>`.
- More than one CSV: `needs recovery`, with the note `more than one CSV uploaded`.
- With an AUC under 0.5, add the note `below 0.5: probabilities may be for the wrong class`.

- [ ] **Step 1: Write the failing end-to-end tests** in `tests/test_predictions_command.py`, reusing `test_notebooks.py`'s fixture pattern. The quiz has question 37 as a `file_upload_question` worth 30 and question 38 a 0-point upload. Students have Feedback files from `canvas feedback`. The labels CSV is in `tmp_path` (outside any repo).
  - `test_scores_each_student_and_writes_report`: one exact CSV, one `predictions (1).csv` with `ID,Prediction` (no penalty, status `valid`), one `.xlsx`, and one with no Q37 file. The Feedback files show `valid`/0, `valid`/0, `needs recovery`, and `missing`. `q37-predictions.md` lists all four, with a "Needs recovery" list naming the xlsx student. The output prints counts only, with no names.
  - `test_recovered_file_wins_and_costs_two_points` (Review Focus 4): add `grading-work/q37-recovered/<student>.csv` for the xlsx student and re-run. They show `recovered`, `Format penalty: 2`.
  - `test_labels_inside_a_repo_that_does_not_ignore_them_are_refused`: exits non-zero with a message naming the labels path. Nothing is written.
  - `test_needs_a_download_first`: same message shape as `notebooks`.
  - `test_question_must_be_a_hand_graded_question`: `--question 5` (auto-scored) gives a clear error.

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_predictions_command.py -q`. Expected: `No such command 'predictions'`.

- [ ] **Step 3: Implement `score_student`, `report` and the `predictions` command.**
  - The command shape follows `notebooks` in `cli.py`.
  - Feedback files are matched to `submissions/` by the student folder name: the Feedback file's stem equals the submission folder name.
  - A Feedback file with no submission folder is skipped and counted.
  - The command prints: `Scored N submissions: V valid, R recovered, X need recovery, U unrecoverable, M missing.` followed by `Wrote <report path>`.

- [ ] **Step 4: Run the tests.** Run: `uv run pytest -q && uv run mypy`. Expected: all pass.

- [ ] **Step 5: Commit.** `git add -A src tests && git commit -m "feat: canvas predictions scores a predictions question by ROC AUC"`

### Task 4: The curve and `canvas curve`

**Files:**
- Modify: `src/canvas_connector/predictions.py` (add `curve`), `src/canvas_connector/cli.py`
- Test: `tests/test_predictions.py` (formula), `tests/test_predictions_command.py` (command)

**Interfaces:**
- Consumes: `read_result`, `write_score`, `read_predictions`, `roc_auc` and `score_student`, to recompute the full AUC.
- Produces:
  - `@dataclass(frozen=True) class CurveSettings: base: float = 25; spread: float = 5; floor: float = 15; top: float = 30; unrecoverable: float = 15; penalty_points: float = 2`
  - `curve(results: dict[str, Result], aucs: dict[str, float], settings: CurveSettings) -> tuple[dict[str, float], float, float]`, giving the scores by student folder, the average and the best.
  - CLI: `canvas curve COURSE ASSIGNMENT --question N --labels PATH [--base] [--spread] [--floor] [--top] [--unrecoverable] [--dry-run] [--term]`. `--labels` is needed to recompute full-precision AUCs.

- [ ] **Step 1: Write the failing tests:**
  - `test_curve_anchor_points`: with AUCs {a: 0.9, b: 0.8, c: 0.7}, the average is 0.8 and the best is 0.9, and the scores are a=30, b=25, c=20.
  - `test_penalty_applies_after_curve_and_floor_holds`: a recovered student at the best AUC gets 28. A recovered student whose curve is 15.5 gets 15, not 13.5.
  - `test_low_auc_floors_at_15`.
  - `test_unrecoverable_15_missing_0`.
  - `test_all_equal_aucs_score_base`: 25 each, and 23 for a penalized one.
  - `test_rounded_to_four_decimals`.
  - Command, `test_curve_refuses_while_any_needs_recovery`: exits non-zero, lists the count, and writes nothing.
  - Command, `test_dry_run_prints_table_and_writes_nothing`.
  - Command, `test_curve_writes_headings_and_summary_and_upload_reads_them` (Review Focus 5): after `canvas curve`, every Q37 heading has a score, and `read_quiz_feedback_file` returns no problems for each file. `grading-summary.md` gains (or replaces) a `# Question 37 (curved)` section with the average, best, a score distribution and the penalized, unrecoverable and missing counts, and no names.
  - Command, `test_rerun_replaces_the_summary_section_not_duplicates`.

- [ ] **Step 2: Run them to see them fail.** Run: `uv run pytest tests/test_predictions.py tests/test_predictions_command.py -q`. Expected: fails on `curve` and the missing command.

- [ ] **Step 3: Implement `curve` and the `curve` command.**
  - If `best == avg`, everyone with an AUC gets `base` before the penalty.
  - The summary section replaces everything from its `# Question N (curved)` heading up to the next `# ` heading, or the end of the file.
  - The dry-run table prints the status, AUC (4 decimals) and score per student folder to the terminal only. That's local, like `canvas upload --dry-run`.

- [ ] **Step 4: Run the tests.** Run: `uv run pytest -q && uv run mypy`. Expected: all pass.

- [ ] **Step 5: Commit.** `git commit -am "feat: canvas curve turns a Course's AUCs into curved scores"`

### Task 5: Skill page, glossary and README

**Files:**
- Create: `skills/grade-assignment/predictions.md`
- Modify: `skills/grade-assignment/quiz.md` (step 3's predictions sentence links to `predictions.md`), `skills/grade-assignment/SKILL.md` (one line naming the page beside the quiz branch), `GLOSSARY.md`, `README.md`

**Interfaces:**
- Consumes: the two commands' exact options from Tasks 3 and 4. `tests/test_plugin.py` checks every `canvas ...` in the skill folder.

- [ ] **Step 1: Write `predictions.md`.** It has the seven steps of spec section 4, with these exact commands:
  - `canvas predictions <course> <assignment> --question 37 --labels <path>`
  - `canvas curve <course> <assignment> --question 37 --labels <path> --dry-run`
  - `canvas curve <course> <assignment> --question 37 --labels <path>`

  It states:
  - the recovery evidence rule: write the recovered CSV only with proof that the rows line up;
  - the tier cut-offs (about 28 and up, the middle, under about 20), which Brad adjusts after the dry run;
  - that comments use brads-voice and that a penalized file's comment names the format problem and the 2 points;
  - that the upload waits for Brad.

  No em dashes.

- [ ] **Step 2: Glossary.** Add **Predictions question** (a quiz file-upload question scored by ROC AUC against hidden labels, then curved per Course; _Avoid_: competition question, leaderboard) and **Recovery** (getting a student's predictions out of a file in the wrong format, with evidence the rows line up; _Avoid_: fixing, conversion) under `## Grading`, in the existing format.

- [ ] **Step 3: README.** Two lines under the grading section: the two commands and what each writes.

- [ ] **Step 4: Run the plugin tests.** Run: `uv run pytest tests/test_plugin.py -q`. Expected: pass.

- [ ] **Step 5: Commit.** `git add skills GLOSSARY.md README.md && git commit -m "docs: predictions grading skill page, glossary and README"`

### Task 6: Field guide: ignore rule on main, Q37 Grading guide section

Done in `/Users/boehmkbc/Desktop/Brads-Folder/UC/ds-ai-field-guide`. Its working copy is on another branch with uncommitted work, so use a separate worktree for the commit and never touch that branch.

- [ ] **Step 1: Ignore rule.**
  - Make a worktree from `origin/main` on a new branch, `chore/ignore-grading-guides`, at `../ds-ai-ignore-grading-guides`.
  - Add the same three lines the working copy has (the comment and `grading-guide*`) after the `/instructor/` rule.
  - Add `changelog.d/ignore-grading-guides.md`, following `changelog.d/README.md`.
  - Commit, push, and open a PR (ending with the Claude Code line).
  - Verify: in the worktree, `git check-ignore -v courses/bana-4080/churn-project/grading-guide.md` prints the rule.

- [ ] **Step 2: Q37 section.**
  - Append `## Q37: Modeling competition (30 points)` to `courses/bana-4080/churn-project/grading-guide.md` in the main working copy. This file is ignored, so there's no commit.
  - The section holds the spec's section 3 content: the scoring table and formula, the labels path `instructor/bana-4080/final-project/test_labels_hidden.csv`, the two commands, recovery notes (one spreadsheet cell; a PDF table with a probability column, confirmed by MonthlyCharges row-for-row; a notebook that never prints the predictions is unrecoverable), the low-AUC causes and the tier guidance. No student names.
  - Verify: `git check-ignore -v` on it in the working copy prints the rule.

### Task 7: Grade Fall 2026 (operational, after the branch is reviewed)

Follow `skills/grade-assignment/predictions.md` for `bana4080-001` and `bana4080-002`, using the installed branch (`uv run canvas ...` from this repo).

- [ ] **Step 1:** UC policy gate; confirm the guide section and that the labels are ignored.
- [ ] **Step 2:** `canvas download` both Courses into the real Student data folder.
  - First copy each Course's `feedback/` to `feedback-q37-backup/`, as the earlier passes did.
  - The download only replaces `submissions/`, but the backup costs nothing.
- [ ] **Step 3:** `canvas predictions` for both Courses.
  - Recover the two known files (the single-cell xlsx and the PDF) into `grading-work/q37-recovered/`, with the evidence under Notes for Brad.
  - Mark the notebook-only upload `Status: unrecoverable`.
  - Re-run. Show Brad the recoveries.
- [ ] **Step 4:** `canvas curve --dry-run` for each Course. Show Brad the table and the tier cut-offs, then run `canvas curve`.
- [ ] **Step 5:** Write comments by tier, reading Part 3 of the question-38 notebook for the middle and low tiers. Update each Grading summary.
- [ ] **Step 6:** Stop. Don't upload: the final project grades wait for Brad.
