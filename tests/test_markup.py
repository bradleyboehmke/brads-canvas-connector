from canvas_connector.markup import html_to_text


def test_html_to_text_keeps_paragraphs_lists_and_links() -> None:
    html = '<p>Hi&nbsp;Brad,</p><ul><li>one</li></ul><p><a href="https://x.edu/a">notes</a></p>'
    assert html_to_text(html) == "Hi Brad,\n\n- one\n\nnotes (https://x.edu/a)"


def test_html_to_text_turns_breaks_into_new_lines_and_drops_scripts() -> None:
    assert html_to_text("line one<br>line two<script>x()</script>") == "line one\nline two"


def test_html_to_text_of_plain_text_is_unchanged() -> None:
    assert html_to_text("Is the homework due Sunday?") == "Is the homework due Sunday?"
