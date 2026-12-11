"""Pushing quizzes: the student quiz file plus its private Answer key become a
Classic Quiz Draft, run end to end against a fake Canvas and a real Course repo."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from fake_canvas import FakeCanvas
from test_push import data_dir, fake, repo, run, write, writes  # noqa: F401  (shared fixtures)

QUIZ = """# Week 1 Reading Quiz

**Module:** 1 — Getting Started
**Points:** 6 (1 pt per question)
**Time limit:** 40 minutes
**Attempts:** Up to 2 — final score is the average of both attempts

> Questions focus on concepts.

---

**Question 1** — *True/False*

Google Colab runs Python in the cloud.

- True
- False

---

**Question 2** — *Multiple Choice*

What does `==` do?

- Assigns a value
- Compares two values — for equality
- Defines a variable

---

**Question 3** — *Multiple Select*

Which are built-in types? *(Select all that apply)*

- `int`
- `float`
- `DataFrame`

---

**Question 4** — *Fill in the Blank*

Learning to code is like learning a new __________.

---

**Question 5** — *Numeric*

What is `7 // 2`?

---

**Question 6** — *Match Each*

Match each task with the best approach:

**Tasks:**

1. Many rows at once
2. Unknown number of retries

**Approaches:**

- A. Vectorized operation (`apply`)
- B. While loop
- C. List comprehension
"""

KEY = """# Week 1 Reading Quiz — Answer Key

---

**Question 1** — *True/False*

Google Colab runs Python in the cloud.

- ✅ True — nothing to install
- False

---

**Question 2** — *Multiple Choice*

What does `==` do?

- Assigns a value — confuses = with ==
- ✅ Compares two values — for equality
- Defines a variable

---

**Question 3** — *Multiple Select* (2 correct)

Which are built-in types?

- ✅ `int`
- ✅ `float`
- `DataFrame` — a pandas type

---

**Question 4** — *Fill in the Blank*

- ✅ language
- ✅ foreign language

---

**Question 5** — *Numeric*

- ✅ 3

---

**Question 6** — *Match Each*

- ✅ 1 → A
- ✅ 2 → B
"""


class FakeQuizzes:
    """Canvas's Classic Quizzes in one Course, created and updated as the connector asks."""

    def __init__(self, fake: FakeCanvas, course_id: int) -> None:
        self.fake = fake
        self.base = f"/courses/{course_id}/quizzes"
        self.quizzes: dict[int, dict[str, Any]] = {}
        self.questions: dict[int, list[dict[str, Any]]] = {}
        self.next_id = 6001
        fake.routes[f"GET {self.base}"] = lambda request: httpx.Response(200, json=list(self.quizzes.values()))
        fake.routes[f"POST {self.base}"] = self.create

    def add(self, settings: dict[str, Any]) -> dict[str, Any]:
        quiz_id = self.next_id
        self.next_id += 1
        quiz = {"id": quiz_id, "published": False, **settings}
        self.quizzes[quiz_id] = quiz
        self.questions[quiz_id] = []
        path = f"{self.base}/{quiz_id}"
        self.fake.routes[f"GET {path}"] = lambda request: httpx.Response(200, json=self.quizzes[quiz_id])
        self.fake.routes[f"PUT {path}"] = lambda request: self.update(quiz_id, request)
        self.fake.routes[f"GET {path}/questions"] = lambda request: httpx.Response(200, json=self.questions[quiz_id])
        self.fake.routes[f"POST {path}/questions"] = lambda request: self.add_question(quiz_id, request)
        return quiz

    def create(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=self.add(json.loads(request.content)["quiz"]))

    def update(self, quiz_id: int, request: httpx.Request) -> httpx.Response:
        self.quizzes[quiz_id].update(json.loads(request.content)["quiz"])
        return httpx.Response(200, json=self.quizzes[quiz_id])

    def add_question(self, quiz_id: int, request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)["question"]
        question_id = 70000 + sum(len(q) for q in self.questions.values()) + len(self.fake.requests)
        # Canvas answers in its own shape: answer_text becomes text, and so on.
        answers = [
            {
                "text": a.get("answer_text", ""),
                "html": a.get("answer_html", ""),
                "weight": a.get("answer_weight", 0),
                "left": a.get("answer_match_left"),
                "right": a.get("answer_match_right"),
                "exact": a.get("answer_exact"),
                "margin": a.get("answer_error_margin"),
            }
            for a in sent.get("answers", [])
        ]
        question = {"id": question_id, **{k: v for k, v in sent.items() if k != "answers"}, "answers": answers}
        self.questions[quiz_id].append(question)
        path = f"{self.base}/{quiz_id}/questions/{question_id}"
        self.fake.routes[f"DELETE {path}"] = lambda request: self.delete_question(quiz_id, question_id)
        return httpx.Response(200, json=question)

    def delete_question(self, quiz_id: int, question_id: int) -> httpx.Response:
        self.questions[quiz_id] = [q for q in self.questions[quiz_id] if q["id"] != question_id]
        return httpx.Response(204)


def quiz_files(repo: Path, key: str | None = KEY) -> Path:
    quiz = write(repo / "assignments" / "quizzes" / "week-01-quiz.md", QUIZ)
    if key is not None:
        write(repo / "instructor" / "answer-keys" / "week-01-quiz-key.md", key)
    return quiz


def sent_questions(fake: FakeCanvas) -> list[dict[str, Any]]:
    return [body["question"] for method, path, body in writes(fake) if method == "POST" and path.endswith("/questions")]


def test_push_builds_a_draft_quiz_from_the_quiz_file_and_its_answer_key(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    FakeQuizzes(fake, 101)
    quiz = quiz_files(repo)

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz))

    assert result.exit_code == 0, result.output
    method, path, body = writes(fake)[0]
    assert (method, path) == ("POST", "/courses/101/quizzes")
    settings = body["quiz"]
    assert settings["title"] == "Week 1 Reading Quiz"
    assert settings["published"] is False
    assert settings["quiz_type"] == "assignment"
    assert settings["time_limit"] == 40
    assert settings["allowed_attempts"] == 2
    assert settings["scoring_policy"] == "keep_average"
    assert "<blockquote>" in settings["description"]
    assert not {"due_at", "lock_at", "unlock_at"} & set(settings)  # a Push never sets dates

    questions = sent_questions(fake)
    assert [q["question_type"] for q in questions] == [
        "true_false_question",
        "multiple_choice_question",
        "multiple_answers_question",
        "short_answer_question",
        "numerical_question",
        "matching_question",
    ]
    assert all(q["points_possible"] == 1 for q in questions)
    true_false, choice, select, blank, numeric, matching = questions
    assert true_false["question_text"] == "<p>Google Colab runs Python in the cloud.</p>\n"
    assert [(a["answer_text"], a["answer_weight"]) for a in true_false["answers"]] == [("True", 100), ("False", 0)]
    assert [(a["answer_html"], a["answer_weight"]) for a in choice["answers"]] == [
        ("Assigns a value", 0),
        ("Compares two values — for equality", 100),
        ("Defines a variable", 0),
    ]
    assert [(a["answer_html"], a["answer_weight"]) for a in select["answers"]] == [
        ("<code>int</code>", 100),
        ("<code>float</code>", 100),
        ("<code>DataFrame</code>", 0),
    ]
    assert [a["answer_text"] for a in blank["answers"]] == ["language", "foreign language"]
    assert numeric["answers"] == [
        {"numerical_answer_type": "exact_answer", "answer_exact": 3.0, "answer_error_margin": 0.0, "answer_weight": 100}
    ]
    assert [(a["answer_match_left"], a["answer_match_right"]) for a in matching["answers"]] == [
        ("Many rows at once", "Vectorized operation (apply)"),
        ("Unknown number of retries", "While loop"),
    ]
    assert matching["matching_answer_incorrect_matches"] == "List comprehension"
    # Saved again after its questions, so Canvas totals the quiz's points.
    assert writes(fake)[-1][:2] == ("PUT", "/courses/101/quizzes/6001")
    assert "Created Draft quiz 'Week 1 Reading Quiz' in bana4080-001-full" in result.output


def test_a_quiz_push_refuses_without_its_answer_key(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    FakeQuizzes(fake, 101)
    quiz = quiz_files(repo, key=None)

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz))

    assert result.exit_code != 0
    assert "No Answer key" in result.output
    assert "instructor/answer-keys/week-01-quiz-key.md" in result.output
    assert writes(fake) == []


def test_a_quiz_push_refuses_an_answer_key_that_does_not_match_and_lists_every_problem(
    fake: FakeCanvas, repo: Path, data_dir: Path
) -> None:
    FakeQuizzes(fake, 101)
    key = (
        KEY.replace("- ✅ Compares two values — for equality", "- Compares two values — for equality")
        .replace("**Question 3** — *Multiple Select* (2 correct)", "**Question 3** — *Multiple Choice*")
        .replace("- `DataFrame` — a pandas type", "- `Series`")
        .replace("- ✅ 2 → B", "- ✅ 2 → D")
    )
    quiz = quiz_files(repo, key)

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz))

    assert result.exit_code != 0
    assert writes(fake) == []
    assert "Question 2: the Answer key marks no correct option" in result.output
    assert "Question 3: the quiz says Multiple Select but the Answer key says Multiple Choice" in result.output
    assert "Question 3: the Answer key's option '`Series`' isn't in the quiz" in result.output
    assert "Question 6: the Answer key matches 2 to D, which isn't an option" in result.output


def test_a_key_given_with_key_is_used_instead_of_the_usual_place(fake: FakeCanvas, repo: Path, tmp_path: Path, data_dir: Path) -> None:
    FakeQuizzes(fake, 101)
    quiz = quiz_files(repo, key=None)
    key = write(tmp_path / "elsewhere" / "key.md", KEY)

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz), "--key", str(key))

    assert result.exit_code == 0, result.output
    assert len(sent_questions(fake)) == 6


def test_pushing_a_quiz_again_replaces_its_settings_and_questions(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    quizzes = FakeQuizzes(fake, 101)
    quiz = quiz_files(repo)
    run(fake, data_dir, "push", "bana4080-001", str(quiz))
    write(quiz, QUIZ.replace("**Time limit:** 40 minutes", "**Time limit:** 30 minutes"))
    fake.requests.clear()

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz))

    assert result.exit_code == 0, result.output
    done = [(method, path) for method, path, _ in writes(fake)]
    assert [m for m, _ in done] == ["DELETE"] * 6 + ["POST"] * 6 + ["PUT"]
    assert done[-1] == ("PUT", "/courses/101/quizzes/6001")
    assert writes(fake)[-1][2]["quiz"]["time_limit"] == 30
    assert len(quizzes.quizzes) == 1 and len(quizzes.questions[6001]) == 6
    assert "Updated Draft quiz 'Week 1 Reading Quiz' in bana4080-001-full" in result.output


def test_pushing_an_unchanged_quiz_sends_nothing(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    FakeQuizzes(fake, 101)
    quiz = quiz_files(repo)
    run(fake, data_dir, "push", "bana4080-001", str(quiz))
    fake.requests.clear()

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz))

    assert result.exit_code == 0, result.output
    assert writes(fake) == []
    assert "is unchanged" in result.output


def test_push_stops_when_a_question_was_edited_in_canvas(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    quizzes = FakeQuizzes(fake, 101)
    quiz = quiz_files(repo)
    run(fake, data_dir, "push", "bana4080-001", str(quiz))
    quizzes.questions[6001][1]["question_text"] = "<p>What does <code>==</code> really do?</p>"
    fake.requests.clear()

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz))

    assert result.exit_code != 0
    assert writes(fake) == []
    assert "was edited in Canvas since your last Push" in result.output
    assert "really do?" in result.output


def test_a_released_quiz_is_refused(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    quizzes = FakeQuizzes(fake, 101)
    quiz = quiz_files(repo)
    run(fake, data_dir, "push", "bana4080-001", str(quiz))
    quizzes.quizzes[6001]["published"] = True
    write(quiz, QUIZ.replace("**Time limit:** 40 minutes", "**Time limit:** 30 minutes"))
    fake.requests.clear()

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz), "--force")

    assert result.exit_code != 0
    assert writes(fake) == []
    assert "is a Released quiz" in result.output


def test_release_publishes_a_pushed_quiz_without_needing_its_answer_key(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    quizzes = FakeQuizzes(fake, 101)
    quiz = quiz_files(repo)
    run(fake, data_dir, "push", "bana4080-001", str(quiz))
    (repo / "instructor" / "answer-keys" / "week-01-quiz-key.md").unlink()
    fake.requests.clear()

    result = run(fake, data_dir, "release", "bana4080-001", str(quiz), answer="y\n")

    assert result.exit_code == 0, result.output
    assert "Release quiz 'Week 1 Reading Quiz' in bana4080-001-full? 42 students will see it" in result.output
    assert writes(fake) == [("PUT", "/courses/101/quizzes/6001", {"quiz": {"published": True}})]
    assert quizzes.quizzes[6001]["published"] is True


def test_a_quiz_push_refuses_a_key_whose_question_text_or_answers_are_written_wrong(
    fake: FakeCanvas, repo: Path, data_dir: Path
) -> None:
    FakeQuizzes(fake, 101)
    key = (
        KEY.replace("**Question 3** — *Multiple Select* (2 correct)", "**Question 3** — *Multiple Select* (3 correct)")
        .replace("**Question 4** — *Fill in the Blank*\n\n", "**Question 4** — *Fill in the Blank*\n\nWhat is `7 // 2`?\n\n")
        .replace("- ✅ language\n- ✅ foreign language", "- ✅ language (also: foreign language)")
    )
    quiz = quiz_files(repo, key)

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz))

    assert result.exit_code != 0
    assert writes(fake) == []
    assert "Question 3: the Answer key says 3 correct but marks 2" in result.output
    assert "Question 4: the Answer key's question text isn't in the quiz's question" in result.output
    assert "Question 4: put each accepted answer on its own ✅ line, not '(also: …)'" in result.output


def test_a_local_image_in_a_quiz_option_points_at_its_copy_in_canvas(fake: FakeCanvas, repo: Path, data_dir: Path) -> None:
    FakeQuizzes(fake, 101)
    fake.routes["POST /courses/101/folders"] = {"id": 77}
    fake.routes["POST /courses/101/files"] = {"upload_url": "https://uploads.example.com/files/abc", "upload_params": {}}
    fake.routes["POST /files/abc"] = lambda request: httpx.Response(201, json={"id": 555})
    write(repo / "assignments" / "quizzes" / "images" / "bars.png", "PNG bytes")
    quiz = quiz_files(repo, KEY.replace("- Defines a variable", "- ![bars](images/bars.png)"))
    write(quiz, QUIZ.replace("- Defines a variable", "- ![bars](images/bars.png)"))

    result = run(fake, data_dir, "push", "bana4080-001", str(quiz))

    assert result.exit_code == 0, result.output
    choice = sent_questions(fake)[1]
    assert choice["answers"][2]["answer_html"] == '<img src="/courses/101/files/555/preview" alt="bars" />'
