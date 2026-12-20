---
name: digest
description: Brad's morning Digest. Runs `canvas digest`, sorts what came in (inbox, new discussion posts, unanswered Open Forum posts, submission comments, tomorrow's announcements, roster changes) into what needs Brad, what the TA can take, and FYI, and drafts replies. Posts nothing.
disable-model-invocation: true
argument-hint: "[--since WHEN] [--course NAME]"
---

Turn what came in since the last Digest into one short triage Brad can act on. The vocabulary (Digest, Staff, Memory file, Student data) is in the repo's `GLOSSARY.md`. Nothing is posted, sent or marked read.

## Ground rules

- **Student data stays in its folder.** The report and the triage live in `course-desk/digest/` in Brad's own Canvas files, with copies in `$CANVAS_DATA_DIR/digest/` when that's set (ADR 0005). Repos and memory get only what identifies no student.
- **Nothing reaches students.** Draft replies stay in the triage file. If Brad asks to post one, that is a separate request: show him the full text first.
- **Item ids are the report's.** Refer to items by their ids (`I2`, `U3`), so Brad can find each one in the report.

## Steps

1. **Run the Digest.** Run `canvas digest --json` with any arguments Brad passed, and read the JSON. `report` is the report's path in Brad's Canvas files and `local` its local copy (null when `CANVAS_DATA_DIR` isn't set); when `partial` is true (`--since`, `--course` or `--term`), the Digest's memory wasn't updated, so mention that to Brad. Done when you have the JSON and its `report` path.

2. **Sort every item** into one of three groups:
   - **Needs Brad:** grades, extensions, accommodations, personal or sensitive matters, complaints, anything about policy or a decision only the instructor makes, and anything that reads as distress.
   - **The TA can take it:** questions about course content, code errors, homework mechanics, how to submit, things a TA would answer in lab.
   - **FYI:** thanks, "never mind, figured it out", roster changes, posts another student already answered correctly, and graded-discussion count lines ("Week 2 Graded Discussion: 14 new posts").

   An unanswered Open Forum post marked overdue (older than 48 hours) never goes in FYI. Give each of tomorrow's announcements a one-line check: wrong dates, the wrong week, links that look broken, or an em dash. Done when every item has a group.

3. **Draft replies.** For each "Needs Brad" item, draft a reply in his voice (the brads-voice skill). For each "The TA can take it" item, write a one-line suggested answer. Done when every item in those two groups has one.

4. **Write the triage** as the report's file name with `-triage` before `.md` (e.g. `2027-01-13-triage.md`, or `2027-01-13-partial-triage.md`): the three groups in that order, each item with its id, who, the Course, one line on what it is, its link, and its draft or suggested answer. End it with a **Follow-ups** list of ready-made requests, one per line, such as `canvas digest clear 48213` (from the item's `entry_id`) for "Still unanswered" items another student already answered. Write it beside `local` when there is one, otherwise in a scratch folder, then save it beside the report with `canvas desk save <file> --kind digest`. Then show Brad the counts per group and the "Needs Brad" list with links. Done when `canvas desk save` has printed the Canvas path and Brad has the summary.

5. **Clear on request.** When Brad says to clear an item ("clear U3"), find its `entry_id` in the JSON and run `canvas digest clear <entry_id>`. Only "Still unanswered" items can be cleared.

6. **Stop.** Nothing is posted. The only writes are the report and the triage, in Brad's own files.

## Scheduled run

A Scheduled run is this Digest started by the cloud schedule rather than by Brad (`GLOSSARY.md`). Its cloud prompt is `/digest Scheduled run`: the words "Scheduled run" mark it as one and are not arguments for `canvas digest`. It counts as a full run, so the Memory file moves forward. Pinning `--term` makes it a partial run that leaves the Memory file alone, so a pinned schedule shows the same items every day until the pin comes off.

- **No one is there to answer.** Follow every step through to saving. Where a step would ask Brad, write the question at the top of the triage instead.
- **Run `canvas` as `uv run canvas`** when `canvas` isn't installed in the cloud environment.
- **End with the file, not a summary.** Your last message is the triage as saved, then the full report (`markdown` from the JSON), word for word, so the session says exactly what the files in Canvas say.
- **Keep a notification short.** If you send one, give counts only (or "failed" and the command), with no student names: it can show on a lock screen.
- **Save and stop.** Save the report and the triage with `canvas desk save` (step 4), then stop. Never post, comment, clear, mark read, push to the repo or open a branch.
- **Always save something.** With nothing new, the triage says "Nothing new" so a missing report means the run didn't happen.
- **On failure**, save a note named like `2027-01-13-0530-failed.md` (Eastern date and time) with `canvas desk save <file> --kind digest`, saying which command failed and its error. When Canvas itself can't be reached or rejects the sign-in, the note can't be saved; the run history is the record.

## Following up

When Brad follows up on a Scheduled run, in its cloud session or locally ("clear U3", "post the reply to I2"), treat each one as a new request. Re-check from the saved report's own start: the report opens with "Since <time>", so run `canvas digest --json --since <N>h`, where N is the whole hours from that time to now, rounded up. Find the item in the result and tell Brad what changed since the report (a reply already came in, the post was edited). The re-check saves its own `-partial` report; that's expected. Then show him exactly what will happen (the ids to clear, the full text of a reply), and act only on his yes. A partial run like this leaves the Memory file alone.
