# Course Desk output lives in Brad's personal Canvas files

The Digest and Week ahead reports, their triage files and the Memory file name students and quote their posts, so they are Student data, but they have to be readable by a scheduled cloud run that has no `CANVAS_DATA_DIR`. They live under `course-desk/` in Brad's personal Canvas files: Canvas is UC's own system for this data, only Brad can open his personal files, and a run anywhere with his token can read and write them. A copy also goes under `CANVAS_DATA_DIR` when that folder exists, for reading in an editor. This narrows ADR 0001 for these reports only; downloaded submissions, Feedback files and Grading summaries stay local.

## Considered Options

- **Local `canvas-data/` only** (the Digest's first version): rejected because a cloud run would lose every report.
- **A Course's Files**: rejected because Course Files can be reached by students and TAs.
- **Google Drive or another outside service**: rejected because it moves FERPA data out of UC's systems.
