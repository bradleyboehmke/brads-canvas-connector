# Grading a quiz's Hand-graded questions

A Classic Quiz has no Canvas rubric: each Hand-graded question (an essay, a file upload) gets its own score and comment. This branch replaces steps 2 to 7 of the skill and covers every Course in the Offering at once, so the same answer gets the same score in every section. The UC policy gate, the ground rules, and steps 8 to 11 still apply, run once per Course. In the ground rules, read "the Grading guide" wherever they say "the Canvas rubric".

## Where things live

The reasons are in ADR 0003 in this repo.

- **The Grading guide** stays in the Course repo, next to the project details it grades (for BANA 4080, `ds-ai-field-guide`, in the project's folder), under a name the repo ignores. Read it there. The only change it ever gets is a section Brad approves in step 1.
- **The connector** (this repo) holds the `canvas` commands and this skill, and nothing about students or grades.
- **Every result** goes in the assignment's folder under `$CANVAS_DATA_DIR`: Feedback files, `matches.md`, your write-up of each listed pair, the TA comparison, flags, the Grading summary, and anything a subagent writes. Nothing about a student's grade goes in either repo or in memory.

## Steps

1. **Confirm the Grading guide.** Ask Brad where the quiz's Grading guide is: an instructor-only Markdown file next to the project details in the Course repo. Check that the repo ignores it (`git check-ignore <path>` prints it); if it doesn't, stop and tell Brad. If there is no guide, stop: nothing is graded without one. Read all of it. Every Hand-graded question you will grade needs a section with its criteria and points. Draft any missing section, for example a short answer, in the guide's own format, and show it to Brad. Go on only after he approves it. Never copy the guide into this repo, into memory, or into Student data. Done when every question to grade has an approved section.

2. **Pass the UC policy gate, then download every Course.** Find the quiz in each Course of the Offering with `canvas assignments <course>`; each Course has its own id. Run `canvas download <course> <id>` for each one. Each student's `quiz-answers.md` holds their answers, any score already given, and any comment on each question (often the TA's). Done when every Course is downloaded and you know which questions already have scores.

3. **Start the Feedback files.** Run `canvas feedback <course> <id>` for each Course. Each file has one section per Hand-graded question. A question Canvas already holds a score for shows `Existing score:` and `Use: existing`. A Predictions question, a predictions file scored by ROC AUC, is graded with [predictions.md](predictions.md): keep its section. Delete the section of any other question that is not graded with the guide: `canvas upload` leaves a missing section alone, but refuses one with no score. Done when every submission has its file and only the questions you will grade have sections.

4. **Grade one question at a time across the Offering.** For each question, read every student's answer in every Course, then fill in that question's section in each Feedback file:
   - the score in the heading, `(5/6)`, in whole points;
   - one line per guide criterion, `- Quantitative evidence: 2/2`. These lines must add up to the score;
   - under `### Comment to student`, a comment in Brad's voice (the brads-voice skill): what earned the points, and one thing to do better;
   - under `### Notes for Brad`: the numbers you checked and whether they hold, the word count, any flag, and, on a question with an existing score, that score and how far it is from yours.

   Use only the student's `quiz-answers.md`; open no notebook or other upload. Check every number the student cites against the guide's reference results and against the student's own answers elsewhere in the quiz. Give a Draft grade even when you are unsure. Then flag the answer in the notes and the Grading summary if it is:
   - copied from the assignment's own examples;
   - invented;
   - inconsistent with the student's other answers;
   - off-topic;
   - uncertain;
   - under 120 or over 300 words.

   Length never changes a score. Flags never go into a comment to a student. Leave `Use: existing` as it is: deciding a disagreement is Brad's call. With many students, hand each question to a subagent with the guide's section, the Feedback file format and every Course's folders, then check its scores against the guide yourself. Done when every section of every file has a score, criteria lines and a comment.

5. **Check for Matching answers.** Run `canvas matches <offering> <assignment>`, for example `canvas matches bana4080 "Final Project Quiz"`. It writes `matches.md` in each Course's assignment folder, listing each pair of answers whose wording overlaps, with its overlap. Read both answers of every listed pair. Write up what matches, under the pair in each Course's Grading summary: copied sentences, the same unusual phrasing, the same mistakes. Two answers that share a structure or the same results are not Matching answers. If a question a TA already graded shows pairs Brad would not call matches, rerun with a higher `--threshold`. Done when every listed pair has your write-up.

6. **Write the Grading summary.** Start `grading-summary.md` in each Course's assignment folder, covering that Course. Include:
   - the score distribution for each question;
   - every flagged answer and why;
   - every group of Matching answers (students in other Courses named with their Course);
   - the TA comparison for each question the TA scored: how often your Draft grade and theirs agree, the mean difference, and every disagreement. A difference of 1 point or more is a disagreement; a half point is agreement. Show each disagreement with both scores and the TA's comment.

   Flags and Matching answers appear here and in the notes only. Done when each Course's summary has every part.

Then go on to step 8 of the skill for each Course. Tell Brad that the dry run says when `canvas upload` will switch the quiz to manual posting so the scores stay Drafts. Tell him too that he decides each disagreement by changing `Use: existing` to `Use: draft`.
