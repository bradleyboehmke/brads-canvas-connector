# Notebook check: design

Date: 2026-12-12. Status: approach approved by Brad; design awaiting his review.

## Intent

Many of Brad's assignments ask students to upload a Jupyter notebook alongside their answers, often as a 0-point quiz question that warns: "failure to submit a properly formatted notebook may result in up to a 10-point deduction." The prompt lists minimal requirements, for example:

- clear section headers for each part of the project;
- all code cells executed with visible outputs;
- every question numbered and labeled;
- markdown explanations where appropriate;
- code that generates the answers submitted in the quiz;
- the notebook runs top to bottom without errors.

Brad wants a repeatable check, in two steps:

1. **Who didn't upload a notebook.**
2. **Which notebooks clearly fail those minimal requirements**: untidy, unorganized, not run. Only the clear failures matter. For each one Brad decides whether to deduct, and how much.

Success: one command and one skill run turn ~100 notebooks into a short list of flagged students, each with the evidence and a proposed deduction, so Brad can decide in minutes and the same process works next term and in other courses.

## Goals

- A tested connector command that does the mechanical checks on every downloaded notebook of an assignment and writes a report into Student data.
- A skill that runs the command, has Claude read only the notebooks that need judgment, and writes a review with proposed deductions for Brad.
- Works for any assignment with notebook uploads: a quiz's file-upload question or an ordinary assignment's upload.

## Non-goals

- **Running notebooks.** Brad decided: read the saved notebooks only, never execute student code. "Runs top to bottom" is judged from the saved file (error outputs, unrun cells, execution order).
- **Applying deductions.** Taking points off a quiz total is a separate connector feature, built later once Brad has decided how deductions should land. This work ends at a review Brad reads.
- **Grading notebook content** (correctness of the analysis). That belongs to the quiz's questions.
- **Checking that quiz answers match notebook outputs number by number.** Out of scope; a reader may note an obvious mismatch.

## Anti-goals

- Penalizing cosmetic things: a filename with Canvas's "(1)" suffix or Colab's "Copy_of_" prefix, a few typos, a missing markdown cell here and there.
- Flagging so many notebooks that Brad has to re-review the class. The bar is "clearly fails."
- Any student information in the repo, a commit, an issue or a PR (ADR 0001).

## Constraints

- Student data stays under `$CANVAS_DATA_DIR`; the report and the review go in the assignment folder.
- Tests never contact real Canvas; the command works on downloaded files, so its tests use a temporary Student data folder (the `matches` command's tests are the prior art).
- Nothing reaches students: this work writes local files only.
- Using Claude on student work depends on UC policy: the skill's first step is the same gate as the grade-assignment skill.

## Approaches considered

- **A. Connector command plus skill (chosen).** `canvas notebooks` does the mechanical checks, tested and reusable; the skill spends Claude's reading only on flagged or borderline notebooks. Most up-front work.
- **B. Skill with a throwaway script.** Faster to build, but untested and outside the connector, where every other Canvas step lives.
- **C. Subagents read every notebook.** Nothing to build, but the most cost per run and inconsistent on mechanical facts like error outputs.

Brad picked A.

## Design

### The command: `canvas notebooks <course> <assignment> [--term]`

Works on what `canvas download` saved; like `matches`, it errors with a hint to run `canvas download` first when there are no downloaded submissions. One Course at a time (an Offering is run once per section, like `download`).

**Finding notebooks.** In each student's submission folder, a notebook is any file whose contents parse as JSON with a `cells` list and an `nbformat` key, whatever its name or extension. Students can upload a notebook without the `.ipynb` extension, and the quiz file prefix (`question-N-`) uses the question's position, which may not match its label, so neither name is reliable.

**Which files count.** Only files the student submitted. `canvas download` saves files attached to submission comments in the same folder with a `comment-` prefix; those are never treated as the student's notebook, but a notebook found among them is reported ("notebook attached to a comment") so a late one sent that way isn't missed. *(Builder's call, confirmed in review.)* Every notebook among the student's files is checked and reported; more than one is itself listed as a fact, not a flag, because an assignment can expect several. There is no "newest" pick: file names carry no time.

**Who has none.** Three groups, reported separately:
- submitted the assignment but uploaded no file at all;
- submitted files, but none is a notebook (an HTML or PDF export, a `.py`, a zip, a link). These are listed with their file names as **not a notebook file**, for the skill and Brad to judge; never treated as "no notebook" automatically *(builder's call)*;
- did not submit at all (the *Missing* list in `submissions.md`). Canvas's test student (named "Student, Test") is left out.

**Per notebook, mechanical facts:**
- file name as uploaded, and whether it ends in `.ipynb`;
- code cells: total, non-empty, never run (no execution count and no outputs);
- out-of-order execution: execution counts that are not increasing down the notebook (a sign it was not run top to bottom);
- error outputs: count and the error names (e.g. `NameError`, `FileNotFoundError`);
- markdown cells: count, and the heading outline (heading lines with their level);
- question labels found: question numbers matched in markdown and code comments by patterns like `Question 12`, `Q12`, `Q 12:`;
- an unreadable or empty file.

**Output.** `notebooks.md` in the assignment folder: a short header (counts), the two no-notebook lists, then one table row per student with the facts above, plus an "Automatic flags" column. Printed to the terminal: counts only and the report path, like `matches`. A `--json` option prints the per-student facts as JSON for the skill.

**Automatic flags** (facts, not judgments; thresholds are module constants):
- no file, or no notebook among the files (the not-a-notebook group);
- not a `.ipynb` file name;
- any error output;
- more than a few code cells never run (default: 3 or more, or over 10% of code cells);
- execution order broken in more than one place;
- no markdown headings, or fewer than 3;
- question labels found for fewer than half the questions the notebook should cover (only when a `--questions 1-36` style range is given; otherwise not computed).

### The skill: `skills/check-notebooks/`

Brad invokes it (`disable-model-invocation: true`), with `<course> <assignment>`; run once per section.

1. **UC policy gate**, as in grade-assignment.
2. **Download** if not already downloaded.
3. **Read the requirements** from the assignment's prompt (the quiz question text in `quiz-answers.md`, or the assignment description). Write them as a checklist at the top of `notebook-review.md` in the assignment folder, with the proposed deduction bar (below). Done when every requirement in the prompt is on the checklist.
4. **Run `canvas notebooks`** (with `--questions` when the prompt implies a question range).
5. **Read only what needs judgment.** Every notebook with an automatic flag, plus a small random sample of unflagged ones as a check on the flags. Subagents read each notebook's cells and judge the requirements code can't: section headers per part, markdown explanations, overall organization. Each gets a verdict: meets the bar, minor issues (no deduction), or clearly fails.
6. **Write the review.** In `notebook-review.md`: the no-notebook lists; each clearly failing notebook with its evidence and a proposed deduction; the minor-issue list without deductions; and a note on what the sample showed. Done when every flagged student has a verdict.
7. **Brad decides.** Present the review; record his decisions in it. No upload (see Non-goals).

**Proposed deduction bar** (Brad decides each case; these are starting points):
- 0: meets the bar, or minor issues only.
- 3: one requirement clearly failed (e.g. no section headers, or a handful of errors).
- 5: several requirements clearly failed, or most code never run.
- 10: no notebook, or a notebook that is essentially empty or unusable. A non-notebook export (HTML, PDF) of a tidy notebook is Brad's call, not automatically 10.

## Decided by Brad

- Read saved notebooks; never run them.
- Approach A.
- Only clear failures are flagged; Brad decides deductions.

## Branch

Built on `feat/quiz-grading` (PR #14, not yet merged), because the prior art (`canvas matches`) and the quiz grading skill doc live there and both change `cli.py` and `GLOSSARY.md`. The PR targets `feat/quiz-grading` and is retargeted to `main` once #14 merges. *(Builder's call.)*

## Left to the builder

- Module layout and names (e.g. a `notebooks.py` beside `matches.py`), the exact regexes, the table's column layout, and the threshold constants.
- How the skill hands notebooks to subagents (e.g. a plain-text rendering of cells written to the assignment folder's `grading-work/`).
- Glossary entry for the new term (e.g. **Notebook check**) and README/CLI help wording.
