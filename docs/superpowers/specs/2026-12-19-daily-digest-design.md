# Daily digest: design

Date: 2026-12-19. Status: design approved by Brad 2026-12-19.

## Intent

Brad teaches several Courses at once (in 27SS: BANA 4080 sections 001 and 002, and BANA 7025 001 in the first half of the term). Every morning he wants to know what came in since he last looked, without clicking through each Course's discussions, every assignment's comments and the Canvas inbox:

- new posts and replies in each Course's discussions;
- new comments students leave on their submissions, on any assignment;
- new Canvas inbox messages.

He also agreed to four additions:

1. **Unanswered posts carry over.** An Open Forum post with no reply from a teacher or TA stays in the digest until one of them replies, however old it is.
2. **Every discussion, not just the Open Forum.** *(Revised by Brad after seeing the first report: one "New discussions" section lists every new thread and student post in any discussion, graded ones included. The earlier filter, questions and replies to staff only, with a count of the rest, was dropped. Then, so a graded discussion week doesn't bring ~70 items: a graded discussion (one with an assignment) shows only student replies to a staff post, plus one line counting its new posts, e.g. "Week 2 Graded Discussion: 14 new posts". Brad picked this over dropping graded discussions entirely or also keeping posts with a question mark.)*
3. **Tomorrow's scheduled announcements**, so a mistake can be caught before they post at 5 AM ET.
4. **Roster changes:** students added or dropped in each Course.

Success: Brad types `/digest` with his coffee and in a few minutes has one page that says what needs him, what the TA can take, and what is FYI, with draft replies for the items that need him. He never has to open Canvas to find out whether something is waiting.

## Goals

- A tested connector command, `canvas digest`, that gathers the items above from every active Course and writes one report into Student data.
- A skill, `/digest`, that runs the command, sorts the items by who should act, and drafts replies in Brad's voice.
- A report written as plain text that still reads well pasted into a Canvas inbox message, because Brad may later send it to the TA that way.

## Non-goals

- **Sending anything.** No replies are posted, no messages sent, nothing marked read. Brad posts replies himself, or asks in the session for a separate step.
- **Sending the digest to the TA.** A later feature; this design only keeps the report in a form that makes it easy.
- **Running on a schedule or in the cloud.** Brad runs it on his Mac for now. He may later run it as a scheduled cloud task, where `$CANVAS_DATA_DIR` doesn't exist and the repo is public; the design keeps that door open (the memory lives in Canvas, below) but builds none of it. In the cloud the report would go out as a Canvas inbox message instead of a file.
- **Grading or notebook checks.** Those are separate commands.

## Anti-goals

- **Changing what Canvas shows as unread.** Opening a conversation through the API marks it read unless told not to; the digest must leave every read state exactly as it found it, in the inbox and in discussions.
- **A digest so long Brad stops reading it.** Routine graded-discussion posts, Brad's own posts and messages, and announcements he wrote are left out.
- **Missing something because a day was skipped.** If Brad doesn't run it over a weekend, Monday's digest covers the whole gap.
- Any Student data in the repo, a commit, an issue or a PR (ADR 0001).

## Constraints

- Student data stays out of the repos. The report and the skill's triage go in `$CANVAS_DATA_DIR/digest/`, one folder for all Terms *(my call: the inbox belongs to no Term, and a per-Term folder would split things when 27SS starts in January)*.
- **The digest's memory lives in Brad's personal Canvas files** (decided by Brad), so a cloud task could use it later with the same token and the data never leaves Canvas. One JSON file, `course-desk/digest-state.json` in "my files" (`users/self/folders`), read at the start of a run and replaced at the end. Never in a Course's Files: a hidden course file is one click from students, and a course copy carries it into the next Course.
- Tests never contact real Canvas (the existing tests' fake client is the prior art).
- Read-only against Courses: the only writes are to the memory file in Brad's own Canvas files. Inbox conversations are read with `auto_mark_as_read=false`. Discussion entries are read through endpoints that don't mark them read; the builder confirms this against a real Course before relying on it (see *Left to the builder*).
- All times shown in Eastern time.
- No UC policy gate: Brad decided the digest runs without asking the policy question each time.

## Approaches considered

- **A. Connector command plus skill (chosen).** The command does the gathering, which needs no judgment and can be tested; the skill spends Claude only on sorting and drafting. Same split as the Notebook check. The command is useful alone when Brad wants just the list.
- **B. The command calls the Claude API itself.** One step, but needs an API key and per-run cost, mixes model calls into a connector that is plain Canvas code, and leaves drafts in a file Brad can't talk back to.
- **C. A skill only, no command.** Least to build, but Claude would write fresh Canvas queries each morning: easy to skip a source one day or mark the inbox read the next.

Brad picked A.

## Design

### The command: `canvas digest [--since WHEN] [--course NAME ...] [--term TERM] [--json]`

**Which Courses.** Every Course Brad teaches whose season is running, in Eastern time *(revised by Brad after the first report; Canvas end dates were unreliable, often unset, and kept fall Courses in until Jan 13)*: Fall Courses from Aug 15 to Dec 31, Spring Courses from Jan 4 to May 15, never Summer Courses (he doesn't teach summer). `--course` (repeatable) limits it to named Courses; `--term` chooses the Term, for testing against a past Term such as 26FS. Unpublished Courses are included: before Jan 5 that's every 27SS Course, and the digest is still worth testing there. *(Builder's call on how "current Term" is worked out from the catalog.)*

**The window.** By default the window starts at the last *full run* on an earlier day, read from the memory file, and ends now. With no memory file it starts 24 hours ago. `--since` overrides it (`--since 2026-12-01`, `--since 48h`). *(My call, in place of the fixed 24-hour window discussed earlier: with the memory in Canvas there is a private place to keep the last run, and it means a skipped weekend isn't missed.)*

- A **full run** is one with no `--course`, `--since` or `--term`. Only a full run records its time in the memory file, and only after the report is written, so a failed or partial run never moves the window and nothing is skipped.
- Because the window starts at the last full run *before today*, every run on the same day covers the whole day so far. Running `canvas digest` to glance and then `/digest` later gives the skill everything, and a same-day rerun's report is a superset of the earlier one, so overwriting `<YYYY-MM-DD>.md` loses nothing. *(My call.)*
- Partial runs write to `<YYYY-MM-DD>-partial.md` so they never overwrite the day's full report.

**Who counts as staff.** For each Course, the users enrolled as Teacher or TA (Brad and the 27SS TA). In discussions and submission comments, staff posts and comments are never items; their replies are what mark a post answered. In the inbox, only Brad's own messages are left out: a message from the TA or another colleague is an item like any other *(my call: a TA writing about a student issue is exactly what Brad wants to see)*.

**The sections of the report**, in this order, each grouped by Course:

1. **Inbox.** Conversations in Brad's inbox with a message from someone other than Brad inside the window. For each: who, the Course it came from (if any), subject, the new messages in full, and whether Canvas shows it unread. Conversations with no Course context are still listed, under "No course".
2. **New discussions.** Any discussion a student started inside the window (the Courses let students create topics), shown in full, and every entry or reply by a student inside the window in any non-graded discussion, with the discussion's title and the post it replies to for context. A graded discussion shows only student replies to a staff post, plus one line with its count of new student posts. Announcements are left out: all three 27SS Courses lock announcements, so students can't reply to them (checked 2026-12-19).
3. **Still unanswered.** The Course's Open Forum is found by title, the discussion whose title contains "Open Forum" (both 27SS Courses have one); a Course without one simply has nothing here. Listed: every student top-level post in the Open Forum, from any date this Term, with no reply from staff anywhere beneath it, marked with its age, unless Brad has cleared it.
4. **Submission comments.** Comments by students inside the window on any submission, with the assignment, the student, the comment, and the staff comment it follows if there is one. Comments by staff are left out.
5. **Tomorrow's announcements.** Announcements scheduled to post between now and the end of tomorrow (Eastern time), with title, Course, post time and the full text, so Brad can proofread them.
6. **Roster changes.** Students added to or dropped from each Course since the last digest. Worked out by comparing today's student list with the one saved in the memory file on the last full run *(my call: Canvas has no reliable "dropped since" query)*. First run: no changes reported, list saved.

A section with nothing in it says "Nothing new." so Brad knows it was checked.

**Format.** Markdown kept close to plain text: `#`/`##` headings, short lines, `-` lists, no tables, no HTML. Message and post bodies are converted from Canvas HTML to plain text (the connector's `markup.py` is the place to look). Every item carries its Canvas link (`html_url`) so Brad can reply in one click, and a short id (`[F3]`, `[I2]`) the skill and Brad can refer to.

**Output.** `$CANVAS_DATA_DIR/digest/<YYYY-MM-DD>.md` (a partial run: `<YYYY-MM-DD>-partial.md`). A same-day rerun overwrites it with a superset, as described under *The window*. Printed to the terminal: counts per section and the report path. `--json` prints the items as JSON for the skill.

**The memory file** holds, as JSON: the time of the last full run; and per Course id, its student list (id and name) from the last full run and the ids of Open Forum posts Brad has cleared. A Course that is no longer active is dropped from the file. Reading or writing it is one or two Canvas calls. If it is missing it is created; if it can't be parsed the command stops with an error rather than overwriting it.

**Clearing a post (decided by Brad).** `canvas digest clear <post-id> ...` adds Open Forum entries to their Course's cleared list, so they leave the "still unanswered" list without anyone posting in Canvas (a "thanks!", a question answered in lab, one another student answered well). The report shows each unanswered post's Canvas entry id beside its short id so the skill can pass it. Nothing in Canvas changes except the memory file.

### The skill: `skills/digest/`

Brad invokes it (`disable-model-invocation: true`), with no arguments or with the command's options passed through. Symlinked into `.claude/skills/` like the others.

1. **Run `canvas digest`** (with `--json`). Done when the report exists.
2. **Sort every item** into one of three groups:
   - **Needs Brad:** grades, extensions, accommodations, personal or sensitive matters, complaints, anything about policy or a decision only the instructor makes, and anything that reads as distress.
   - **The TA can take it:** questions about course content, code errors, homework mechanics, how to submit, things a TA would answer in lab.
   - **FYI:** thanks, "never mind, figured it out", roster changes, posts already answered by another student correctly.

   Every unanswered Open Forum post older than 48 hours goes in the first two groups regardless, marked as overdue. Tomorrow's announcements get a one-line check: wrong dates, wrong week, broken-looking links.
3. **Draft replies** for each "Needs Brad" item, in Brad's voice (the brads-voice skill), and a one-line suggested answer for each "The TA can take it" item.
4. **Write the triage** to `$CANVAS_DATA_DIR/digest/<YYYY-MM-DD>-triage.md`: the three groups, each item's id and link, the drafts. Show Brad the summary (counts per group and the "Needs Brad" list) in the session.
5. **Clear on request.** When Brad says to clear an item ("clear F3"), run `canvas digest clear` with its entry id.
6. **Stop.** Nothing is posted. If Brad asks to post a reply, that is a separate request and follows the usual rule: show the full text first.

## Decided by Brad

- Runs locally on his Mac, by hand, for now.
- Approach A: `canvas digest` plus a `/digest` skill.
- Sources: Open Forum posts and replies, student comments on any assignment, Canvas inbox; plus the four additions above.
- The report may later be sent to the TA through the Canvas inbox, so it should read as plain text.
- The digest's memory lives in his personal Canvas files, so a later move to a cloud task loses nothing.
- The skill asks no UC policy question.
- Unanswered Open Forum posts leave the list when staff reply in Canvas or when he clears them in the session.

## Left to the builder

- Module layout (e.g. `digest.py` beside `announcements.py`), dataclass names, the memory file's exact JSON shape, and how the Canvas file upload is wrapped (Canvas uploads take three steps; replace by uploading with `on_duplicate=overwrite`).
- How submission comments are fetched efficiently (e.g. one `students/submissions` call per Course with `include[]=submission_comments`, paged), as long as no comment in the window is missed.
- Confirming against a real Course (26FS, read-only) that the discussion and inbox endpoints used leave read state unchanged; documenting the check in the PR.
- Glossary entries (e.g. **Digest**, **Staff**), README and CLI help wording.
- A new branch off `main` (`feat/daily-digest`).
