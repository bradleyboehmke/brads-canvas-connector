# Grading guides live beside the project they grade; every grading result lives in Student data

Quiz grading spans three places, each holding one kind of thing:

- **The Grading guide** is the instructor's material. It stays in the Course repo (for BANA 4080, `ds-ai-field-guide`), next to the project details it grades, under a name that repo ignores. That way the guide is edited and versioned in the same place as the project it grades.
- **The connector** is this repo. It holds only the `canvas` commands and the grading skill.
- **Everything the grading produces** goes in the assignment's folder under `$CANVAS_DATA_DIR` (ADR 0001). That includes Feedback files, Draft grades, comments, flags, Matching answers, the TA comparison and the Grading summary.

This puts an instructor-only file in a public repo, protected only by an ignore rule. ADR 0001 refused that trade for Student data. It is accepted here because a Grading guide holds no student's work or grades: its rubric, reference results and example answers are the instructor's. Anything drawn from a real submission belongs in Student data instead.

## Considered Options

- **Grading guide in this repo**: rejected. It would separate the guide from the project it grades and tie course material to the tool.
- **Grading guide in Student data**: rejected. The guide is course material, reused each Term, while Student data is per Term and per Course.
