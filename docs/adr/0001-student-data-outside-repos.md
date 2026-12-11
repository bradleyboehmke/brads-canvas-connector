# Student data lives in one folder outside every repo

Submissions, rosters, gradebook exports and Feedback files are FERPA-protected, and both this repo and the Course repos are public on GitHub. All Student data goes under a single `UC/canvas-data/<term>/<course>/<assignment>/` folder that sits beside the repos rather than inside any of them, so keeping it private never depends on a `.gitignore` rule being present and correct. The connector finds the folder through the `CANVAS_DATA_DIR` environment variable and refuses any folder inside a git working tree.

## Considered Options

- **Each Course repo's gitignored `grading/` folder** (the earlier BANA 7075 practice): rejected because one missing or mistyped ignore rule in any public repo would publish student work.
