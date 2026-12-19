# Daily digest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `canvas digest` gathers what came in since the last run (inbox, Open Forum, other discussions, submission comments, tomorrow's announcements, roster changes) from every active Course into one plain-text report, and the `/digest` skill sorts and drafts replies from it.

**Architecture:** Three new modules: `digest_memory.py` (the memory file in Brad's personal Canvas files), `digest_sources.py` (one function per Canvas source, each returning `Item`s), and `digest.py` (the window, building the `Digest`, rendering Markdown and JSON). `cli.py` gains a `digest` group with a `clear` subcommand. A skill in `skills/digest/` runs the command.

**Tech Stack:** Python 3.12, click, httpx, pytest with `tests/fake_canvas.py`, mypy strict. No new dependencies (HTML to text uses the stdlib `html.parser`).

**Spec:** `docs/superpowers/specs/2026-12-19-daily-digest-design.md`

> **Note (after implementation):** Brad revised four things after seeing the first real report, and the spec records them: one "New discussions" section (graded discussions show only replies to staff plus a count), Term labels when two Terms are in a run, a one-line "Replying to", and active Courses by season (Fall Aug 15 to Dec 31, Spring Jan 4 to May 15, never Summer). Submission comments come from GraphQL, not REST. Where this plan differs, the spec and the code are current.

## Global Constraints

- Never change read state: inbox conversations are opened only with `auto_mark_as_read=false`; discussions only through `GET .../discussion_topics` and `GET .../discussion_topics/:id/view`.
- The only Canvas writes are to `course-desk/digest-state.json` in Brad's personal files (`/users/self/...`). Never a Course's Files. Tests assert `fake.writes()` touches only `/users/self/` paths and the upload URL.
- Report and triage go in `$CANVAS_DATA_DIR/digest/` (`student_data_folder(os.environ) / "digest"`); never in the repo. Test fixtures use made-up names only.
- All times shown in Eastern time: `EASTERN = ZoneInfo("America/New_York")`.
- Report format: `#`/`##` headings, `-` lists, short lines, no tables, no HTML. Each section with no items says `Nothing new.`
- A full run is one with no `--course`, `--since` or `--term`; only a full run saves the memory's window and rosters.
- Staff = users enrolled as Teacher or TA in that Course. Staff posts and comments are never items; in the inbox only Brad's own messages are left out.
- Branch: `feat/daily-digest` off `main`. Brad's standing rule: nothing is committed unless he asks; the commit steps below run only once he has said to commit on this branch.

## Review Focus

1. **Discussion view not ready.** Canvas answers `GET .../view` with 503 while it builds the cached thread. Expected: retry up to 3 times with `client.pause(2)`, then stop with an error naming the Course and topic, and save nothing. Test in Task 4.
2. **Memory file damaged or hand-edited.** Expected: the command stops with an error saying the file couldn't be read and where it is; it never overwrites it. Test in Task 2.
3. **A Course with no Open Forum.** Expected: that Course's Open Forum section says `No Open Forum found.` and the rest of the digest runs. Test in Task 4.
4. **Deleted and anonymous entries.** A deleted entry (`deleted: true`, no `message`) is never an item but still counts as a parent of its replies; an entry with no `user_id` is treated as a student. Test in Task 4.
5. **Brad already answered an inbox message.** A conversation whose newest message is Brad's still lists the student's messages in the window, marked `(you replied)`, so the skill can put it in FYI. Test in Task 3.

---

### Task 1: Course end dates and active Courses

**Files:**
- Modify: `src/canvas_connector/courses.py` (`Course`, `parse_course`, `CourseCatalog.load`, new `CourseCatalog.active`)
- Test: `tests/test_courses.py`

**Interfaces:**
- Produces: `Course.end_at: datetime | None = None` (new last field, default None); `CourseCatalog.active(now: datetime, term: str | None = None) -> list[Course]`.

The catalog request adds `"include[]": ["term"]`. `end_at` is the course's `end_at`, else its term's `end_at`, else None (parsed from ISO, aware).

`active` rule: never Sandboxes. With `term` given: every Course in that Term, whatever its end date (for testing on past Terms). Without: every Course whose `end_at` is in the future, plus every Course with no `end_at` whose Term is `default_term()` or later. If no Course is published, `default_term()` raises; use the newest Term present instead. Sorted by `qualified_name`.

- [ ] **Step 1: Write the failing tests**

```python
def test_end_date_comes_from_the_course_then_its_term(): ...
    # course end_at "2027-02-28T05:00:00Z" -> that; course None + term end_at "2027-01-13T05:00:00Z" -> term's; both None -> None
def test_active_keeps_courses_that_have_not_ended():
    # now = 2027-02-01 ET; 7025 (end 2027-02-28) in, 7075 26FS (end 2026-12-23) out,
    # 4080-002 27SS (no end, Term 27SS = default) in, a 25FS Course with no end out, sandbox out
def test_active_with_a_term_returns_that_terms_courses_even_if_ended(): ...
```

- [ ] **Step 2: Run** `uv run pytest tests/test_courses.py -q` — Expected: the three new tests FAIL.
- [ ] **Step 3: Implement** as described above.
- [ ] **Step 4: Run** `uv run pytest -q && uv run mypy` — Expected: all pass.
- [ ] **Step 5: Commit** `feat: courses know their end date; catalog lists active Courses`

---

### Task 2: The memory file in Brad's Canvas files

**Files:**
- Modify: `src/canvas_connector/client.py` (`send_file` gains `on_duplicate: str = "rename"`)
- Create: `src/canvas_connector/digest_memory.py`
- Test: `tests/test_digest_memory.py`

**Interfaces:**
- Produces:
  ```python
  MEMORY_FOLDER = "course-desk"; MEMORY_FILE = "digest-state.json"
  @dataclass
  class CourseMemory:
      name: str                      # qualified_name, for a human reading the file
      baseline: list[dict[str, Any]] # [{"id": int, "name": str}] students at the start of today's window
      latest: list[dict[str, Any]]   # students at the last full run
      cleared: list[int]             # Open Forum entry ids Brad cleared
  @dataclass
  class Memory:
      last_full_run: datetime | None = None
      window_start: datetime | None = None   # the start today's full runs use
      courses: dict[int, CourseMemory] = field(default_factory=dict)
  class DamagedMemory(ValueError): ...   # a ValueError, so the CLI shows it as one line
  def load_memory(client: CanvasClient) -> Memory          # missing folder or file -> Memory()
  def save_memory(client: CanvasClient, memory: Memory) -> None
  ```

JSON on disk: `{"version": 1, "last_full_run": iso|null, "window_start": iso|null, "courses": {"<id>": {"name", "baseline", "latest", "cleared"}}}`.
Find: `GET /users/self/folders/by_path/course-desk` (404 → missing; the last folder in the list is the one), then `GET /folders/:id/files` and pick `display_name == MEMORY_FILE`, then `client.download(file["url"])`. Save: create the folder if missing with `POST /users/self/folders {"name": "course-desk", "parent_folder_path": "/"}`, then `client.send_file("/users/self/files", MEMORY_FILE, data, "application/json", folder_id, on_duplicate="overwrite")`.

- [ ] **Step 1: Write the failing tests**

```python
def test_no_folder_means_an_empty_memory(): assert load_memory(client) == Memory()
def test_memory_round_trips_through_canvas_files():  # save then serve the uploaded bytes back to load
def test_saving_creates_the_folder_once_and_overwrites_the_file():
    # POST /users/self/folders only when by_path 404s; the upload ticket body has on_duplicate == "overwrite"
def test_a_damaged_memory_file_stops_with_an_error_and_is_not_overwritten():
    # file bytes b"{not json" -> DamagedMemory whose message contains "course-desk/digest-state.json"; fake.writes() == []
```

- [ ] **Step 2: Run** `uv run pytest tests/test_digest_memory.py -q` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `on_duplicate` and the module.
- [ ] **Step 4: Run** `uv run pytest -q && uv run mypy` — Expected: all pass.
- [ ] **Step 5: Commit** `feat: digest memory kept in personal Canvas files`

---

### Task 3: Items, staff, HTML to text, and the inbox

**Files:**
- Modify: `src/canvas_connector/markup.py` (add `html_to_text`)
- Create: `src/canvas_connector/digest_sources.py`
- Test: `tests/test_digest_sources.py`, `tests/test_markup.py` (create if absent)

**Interfaces:**
- Produces:
  ```python
  def html_to_text(html: str) -> str   # markup.py: paragraphs and <br> -> newlines, <li> -> "- ", links -> "text (url)", entities decoded, runs of blank lines collapsed, stripped
  @dataclass(frozen=True)
  class Item:
      kind: str                 # "inbox" | "forum" | "unanswered" | "discussion" | "topic" | "comment" | "announcement" | "added" | "dropped"
      course: Course | None
      when: datetime            # aware, UTC from Canvas
      who: str
      title: str                # subject, topic title or assignment name
      body: str                 # plain text
      url: str
      context: str = ""         # the post replied to, or the staff comment it follows
      entry_id: int | None = None   # Canvas entry id, for "unanswered" (clearing)
      note: str = ""            # "unread", "(you replied)", "overdue 3 days" etc.
  def staff_ids(client: CanvasClient, course: Course) -> set[int]
      # GET /courses/:id/users with enrollment_type[] = ["teacher", "ta"]
  def inbox_items(client: CanvasClient, me: int, since: datetime, courses: Sequence[Course]) -> list[Item]
  ```

Inbox: `GET /conversations` (`scope=inbox`, all pages); keep those with `last_message_at >= since`; for each `GET /conversations/:id` with `auto_mark_as_read=false`; one item per message with `created_at >= since` and `author_id != me`. `course` from `context_code` (`course_<id>`) matched to the given Courses, else None. `who` from `participants`. `note`: `"unread"` when the conversation's `workflow_state == "unread"`; `"(you replied)"` appended when the conversation's newest message is Brad's. `url`: `<web>/conversations#filter=type=inbox&conversation_id=<id>` where `<web>` is the client's base URL (add a read-only `CanvasClient.web_url: str` set in `__init__`).

- [ ] **Step 1: Write the failing tests**

```python
def test_html_to_text_keeps_paragraphs_lists_and_links():
    assert html_to_text('<p>Hi&nbsp;Brad,</p><ul><li>one</li></ul><p><a href="https://x.edu/a">notes</a></p>') == "Hi Brad,\n\n- one\n\nnotes (https://x.edu/a)"
def test_staff_are_teachers_and_tas(): ...
def test_inbox_lists_new_messages_from_others_and_never_marks_them_read():
    # every /conversations/:id request has auto_mark_as_read=false; Brad's own message absent
def test_inbox_message_from_the_ta_is_an_item(): ...
def test_inbox_marks_conversations_brad_already_answered():   # note contains "(you replied)"
def test_inbox_message_without_a_course_has_course_none(): ...
```

- [ ] **Step 2: Run** `uv run pytest tests/test_digest_sources.py tests/test_markup.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q && uv run mypy` — Expected: all pass.
- [ ] **Step 5: Commit** `feat: digest reads the inbox without marking it read`

---

### Task 4: Discussions (Open Forum, unanswered, other discussions)

**Files:**
- Modify: `src/canvas_connector/digest_sources.py`
- Test: `tests/test_digest_sources.py`

**Interfaces:**
- Consumes: `Item`, `staff_ids`, `html_to_text`.
- Produces:
  ```python
  @dataclass(frozen=True)
  class Discussions:
      items: list[Item]                 # kinds "forum", "unanswered", "discussion", "topic"
      left_out: dict[str, int]          # topic title -> new student entries not shown
      has_open_forum: bool
  def discussion_items(client: CanvasClient, course: Course, staff: set[int], since: datetime,
                       now: datetime, cleared: set[int]) -> Discussions
  def open_forum_entry_ids(client: CanvasClient, course: Course) -> set[int]   # for `digest clear`
  ```

Topics: `GET /courses/:id/discussion_topics` (all pages; announcements are not in this list). Open Forum = first topic whose title contains "open forum" (case ignored). Read `GET .../view` for the Open Forum always, and for any other topic whose `last_reply_at >= since`, or that a student posted (`author.id` not in staff) with `posted_at >= since`. On 503, retry 3 times with `client.pause(2)`, then raise `CanvasError` naming the Course and topic.

Walk `view` (nested `replies`); a user is staff when `user_id in staff`; no `user_id` = student; skip `deleted` entries as items but keep them as parents.
- **forum:** Open Forum student entries with `created_at >= since`; `context` = the parent's text (first 300 chars) when it has one.
- **unanswered:** Open Forum top-level student entries, any date, with no staff entry anywhere beneath, whose id is not in `cleared`; `entry_id` set; `note` = `"overdue N days"` when older than 48 hours, else `"N hours old"`.
- **topic:** a student-started topic with `posted_at >= since`; body = its message.
- **discussion:** other topics' student entries with `created_at >= since` whose text contains `?` or whose parent is staff. Every other new student entry adds 1 to `left_out[title]`.
- `url`: the topic's `html_url`, plus `#entry-<id>` for entries.

- [ ] **Step 1: Write the failing tests**

```python
def test_new_open_forum_posts_and_replies_are_items_with_their_parent_as_context(): ...
def test_a_post_with_a_staff_reply_beneath_is_answered():          # not in unanswered
def test_an_unanswered_post_stays_listed_however_old_and_is_marked_overdue_after_48_hours(): ...
def test_a_cleared_post_is_not_listed_as_unanswered(): ...
def test_other_discussions_show_questions_and_replies_to_staff_and_count_the_rest():
    # 3 new graded posts: one with "?", one replying to Brad, one plain -> 2 items, left_out == {"Week 2 Graded Discussion": 1}
def test_a_topic_a_student_started_is_shown_in_full(): ...
def test_quiet_topics_are_not_opened():    # no /view request for a topic with last_reply_at before since
def test_deleted_entries_are_skipped_and_anonymous_entries_count_as_students(): ...
def test_a_course_without_an_open_forum_still_reads_other_discussions():   # has_open_forum is False
def test_a_view_that_stays_unavailable_stops_with_the_topic_named():
    # /view returns 503 four times -> CanvasError mentioning "Course Open Forum"; three pauses
```

- [ ] **Step 2: Run** `uv run pytest tests/test_digest_sources.py -q` — Expected: new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q && uv run mypy` — Expected: all pass.
- [ ] **Step 5: Commit** `feat: digest reads Open Forum and other discussions`

---

### Task 5: Submission comments, tomorrow's announcements, roster changes

**Files:**
- Modify: `src/canvas_connector/digest_sources.py`
- Test: `tests/test_digest_sources.py`

**Interfaces:**
- Consumes: `Item`, `list_assignments(client, course)` from `assignments.py`, `Student` from `roster.py`.
- Produces:
  ```python
  def comment_items(client: CanvasClient, course: Course, staff: set[int], since: datetime) -> list[Item]
  def announcement_items(client: CanvasClient, course: Course, now: datetime) -> list[Item]
  def roster_items(course: Course, current: Sequence[Student], baseline: Sequence[dict[str, Any]] | None, now: datetime) -> list[Item]
  ```

- **comment:** `GET /courses/:id/students/submissions` with `student_ids[]=all`, `include[]=submission_comments` (all pages). One item per comment with `created_at >= since` whose `author_id` is not staff; `title` = the assignment's name (from `list_assignments`, else `"Assignment <id>"`); `context` = the latest staff comment before it on that submission; `url` = `<web>/courses/<cid>/gradebook/speed_grader?assignment_id=<aid>&student_id=<uid>`.
- **announcement:** `GET /courses/:id/discussion_topics` with `only_announcements=true`; items whose `delayed_post_at` is after `now` and before midnight at the end of tomorrow in `EASTERN`; `when` = that post time; body = full message as text.
- **added / dropped:** compare ids; `baseline is None` → no items (first run). `who` = student name.

- [ ] **Step 1: Write the failing tests**

```python
def test_student_comments_in_the_window_are_items_with_the_staff_comment_they_follow(): ...
def test_staff_comments_and_older_comments_are_left_out(): ...
def test_announcements_scheduled_before_the_end_of_tomorrow_eastern_are_listed():
    # now 2027-03-13 20:00 ET; one at 2027-03-15T09:00Z (05:00 EDT Mar 15) out, one at 2027-03-14T09:00Z in
def test_roster_changes_list_added_and_dropped_students(): ...
def test_the_first_run_reports_no_roster_changes(): ...
```

- [ ] **Step 2: Run** `uv run pytest tests/test_digest_sources.py -q` — Expected: new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q && uv run mypy` — Expected: all pass.
- [ ] **Step 5: Commit** `feat: digest reads submission comments, scheduled announcements and roster changes`

---

### Task 6: The window, building the digest, and the report

**Files:**
- Create: `src/canvas_connector/digest.py`
- Test: `tests/test_digest.py`

**Interfaces:**
- Consumes: Tasks 1–5.
- Produces:
  ```python
  EASTERN = ZoneInfo("America/New_York")
  SECTIONS = [(("inbox",), "Inbox", "I"), (("forum",), "Open Forum", "F"), (("unanswered",), "Still unanswered", "U"),
              (("topic", "discussion"), "Other discussions", "D"), (("comment",), "Submission comments", "C"),
              (("announcement",), "Tomorrow's announcements", "A"), (("added", "dropped"), "Roster changes", "R")]
  # (item kinds, heading, short-id prefix), in report order
  def window_start(memory: Memory, since: datetime | None, now: datetime) -> datetime
  def parse_since(text: str, now: datetime) -> datetime     # "48h", "3d", or a date "2026-12-01" (midnight ET)
  @dataclass
  class Digest:
      start: datetime; end: datetime; courses: list[Course]
      items: list[Item]; left_out: dict[tuple[int, str], int]; no_open_forum: list[Course]
      rosters: dict[int, list[Student]]
  def build_digest(client: CanvasClient, courses: Sequence[Course], memory: Memory, start: datetime, now: datetime) -> Digest
  def remember(memory: Memory, digest: Digest, now: datetime) -> Memory   # the memory a full run saves
  def render_markdown(digest: Digest) -> str
  def render_json(digest: Digest) -> str
  def report_path(folder: Path, now: datetime, partial: bool) -> Path   # <folder>/<YYYY-MM-DD>.md or -partial.md, date in EASTERN
  ```

`window_start`: `since` if given; else no `last_full_run` → `now - 24h`; else `last_full_run` on an earlier ET day → `last_full_run`; else (a full run earlier today) → `memory.window_start`.
`remember`: `last_full_run = now`, `window_start = start`; per Course: if the last full run was an earlier ET day, `baseline = old latest`; `latest = current students`; keep `cleared`; drop Courses not in `digest.courses`. `build_digest` uses each Course's `baseline` for roster changes, or `latest` on a new day (same rule), and `cleared` for unanswered; "added"/"dropped" both render under Roster changes.

Report layout (exact headings):
```
# Daily digest, <Sat Dec 19, 2026 7:02 AM ET>
Since <Fri Dec 18 7:05 AM ET>. Courses: bana4080-001, bana4080-002, bana7025-001.

## Inbox
### bana4080-001            (Courses in catalog order; "No course" last)
- [I1] <who>, <Dec 18 9:14 PM> (unread): <title>
  <body, indented two spaces>
  <url>
...
## Still unanswered
- [U1] <who>, <age note>: <first line>  (clear id: <entry_id>)
```
Short ids are numbered per section in report order. Empty section: `Nothing new.` A Course with no Open Forum gets `No Open Forum found.` under Open Forum. Left-out counts render as `- <title>: <n> other new posts` at the end of Other discussions. JSON: `{"start", "end", "courses": [qualified names], "items": [{"id": "I1", "kind", "course", "when", "who", "title", "body", "url", "context", "entry_id", "note"}], "left_out": [...]}` with ids matching the Markdown.

- [ ] **Step 1: Write the failing tests**

```python
def test_first_run_looks_back_24_hours(): ...
def test_next_day_starts_at_the_last_full_run(): ...
def test_a_same_day_rerun_covers_the_whole_day():   # returns memory.window_start, not last_full_run
def test_since_overrides_the_memory(): ...
def test_parse_since_reads_hours_days_and_dates(): ...
def test_remember_moves_the_roster_baseline_only_on_a_new_day(): ...
def test_remember_drops_courses_that_are_no_longer_active_and_keeps_cleared(): ...
def test_report_lists_every_section_and_says_nothing_new_when_empty():
    for heading in ["## Inbox", "## Open Forum", "## Still unanswered", "## Other discussions",
                    "## Submission comments", "## Tomorrow's announcements", "## Roster changes"]: assert heading in md
def test_report_has_no_tables_or_html():    # no "|" table rows, no "<" tags
def test_json_ids_match_the_markdown_ids(): ...
def test_partial_runs_write_a_separate_file(): ...
```

- [ ] **Step 2: Run** `uv run pytest tests/test_digest.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q && uv run mypy` — Expected: all pass.
- [ ] **Step 5: Commit** `feat: digest window, build and report`

---

### Task 7: The `canvas digest` command and `canvas digest clear`

**Files:**
- Modify: `src/canvas_connector/cli.py`
- Test: `tests/test_digest_command.py`

**Interfaces:**
- Consumes: `CourseCatalog.active`, `load_memory`/`save_memory`, `build_digest`, `remember`, renderers, `open_forum_entry_ids`, `student_data_folder`.
- Produces: `canvas digest [--since WHEN] [--course NAME]... [--term TERM] [--json]` and `canvas digest clear ENTRY_ID...`.

`digest` is a `click.group(invoke_without_command=True)`. Courses: `--course` names resolved with `catalog.resolve` (an Offering expands to its sections), else `catalog.active(now, term)`. Me: `GET /users/self` → id. Flow: load memory → start → build → write report (`report_path(student_data_folder(os.environ) / "digest", ...)`, folder created) → if full run, `save_memory(remember(...))`. Terminal: one line per section with its count, then the report path; `--json` prints `render_json` instead and still writes the file. `clear`: load memory, find each id in the active Courses' `open_forum_entry_ids`, add it to that Course's `cleared`, save; unknown id → error naming it, nothing saved; print what was cleared.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_full_run_writes_the_report_and_saves_the_memory(tmp_path, monkeypatch):
    # CANVAS_DATA_DIR=tmp_path; file at tmp_path/"digest"/"2026-12-19.md"; one upload to /users/self/files
def test_a_partial_run_does_not_save_the_memory():   # --course bana4080-001: -partial.md, no POST to /users/self/files
def test_the_only_writes_are_to_brads_own_files():
    assert all("/users/self/" in str(r.url) or "upload" in str(r.url) for r in fake.writes())
def test_json_prints_items(): ...
def test_clear_adds_the_entry_to_its_courses_cleared_list(): ...
def test_clear_with_an_unknown_id_saves_nothing(): ...
def test_a_canvas_failure_saves_no_memory():   # build raises -> exit code 1, no upload
```

- [ ] **Step 2: Run** `uv run pytest tests/test_digest_command.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q && uv run mypy` — Expected: all pass.
- [ ] **Step 5: Commit** `feat: canvas digest command`

---

### Task 8: The skill, docs, and a live read-state check

**Files:**
- Create: `skills/digest/SKILL.md`; symlink `.claude/skills/digest -> ../../skills/digest`
- Modify: `GLOSSARY.md` (add **Digest**, **Staff**, **Memory file**), `README.md` (the command and the skill)

The skill (frontmatter `name: digest`, `disable-model-invocation: true`, `argument-hint: [--since WHEN] [--course NAME]`) follows the spec's skill steps 1–6 exactly: run `canvas digest --json` with any arguments passed through; sort every item into **Needs Brad**, **The TA can take it**, **FYI** with the spec's rules (unanswered posts overdue after 48 hours never go to FYI; tomorrow's announcements get a one-line check); draft replies for Needs Brad with the brads-voice skill and a one-line answer for the TA's items; write `<YYYY-MM-DD>-triage.md` beside the report; show counts and the Needs Brad list; run `canvas digest clear <entry_id>` when Brad says "clear U3"; post nothing. No UC policy question (decided by Brad).

- [ ] **Step 1: Write the skill, glossary and README entries.**
- [ ] **Step 2: Live read-state check (read-only, real Canvas).** Note each topic's `unread_count` and the inbox's unread conversations, run `canvas digest --term 26FS --since 30d`, then read them again. Expected: identical. Record the result (counts only, no names) for the PR description. `--term` makes it a partial run, so it must not create or change `course-desk/digest-state.json`; confirm that.
- [ ] **Step 3: Run** `uv run pytest -q && uv run mypy` — Expected: all pass.
- [ ] **Step 4: Commit** `feat: /digest skill and docs`
