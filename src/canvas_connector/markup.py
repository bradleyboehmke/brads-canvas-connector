"""Markup: turn a markdown or Quarto file from a Course repo into Canvas HTML.

Canvas keeps inline styles but drops stylesheets and classes, so highlighted
code and callouts are styled inline. Code in Quarto files is shown, never run.
"""

from __future__ import annotations

import html
from html.parser import HTMLParser
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.attrs import attrs_plugin
from mdit_py_plugins.container import container_plugin
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound


@dataclass(frozen=True)
class Source:
    """A Course repo file split into its title and its markdown body."""

    title: str
    body: str


def read_source(text: str, name: str) -> Source:
    """Split a file into its title and the rest. The title is a Quarto `title:`
    in the front matter, or else the leading `# ` heading."""
    text = text.lstrip()
    title = None
    if text.startswith("---\n"):
        header, _, text = text[4:].partition("\n---")
        text = text.partition("\n")[2]
        title = _front_matter_title(header)
    if title is None:
        first, _, rest = text.lstrip().partition("\n")
        if not first.startswith("# "):
            raise ValueError(f"{name} has no title: start it with a '# ' heading or give it a title in its front matter.")
        title, text = _strip_attributes(first[2:]), rest
    return Source(title, text.strip() + "\n")


ImageSource = Callable[[str], str]
"""Where a local image, given as written in the file, lives in Canvas."""


def to_html(markdown: str, image_source: ImageSource | None = None) -> str:
    return str(_MARKDOWN.render(_prepare(markdown), {"image_source": image_source}))


def local_images(markdown: str) -> list[str]:
    """The images a file points to inside the Course repo, as written in it."""
    found: list[str] = []
    for token in _MARKDOWN.parse(_prepare(markdown)):
        for child in token.children or []:
            src = str(child.attrGet("src") or "")
            if child.type == "image" and _is_local(src) and src not in found:
                found.append(src)
    return found


def _is_local(src: str) -> bool:
    return bool(src) and not re.match(r"^([a-z][a-z0-9+.-]*:|/|#)", src, re.IGNORECASE)


def _render_image(self: Any, tokens: Sequence[Token], idx: int, options: Any, env: Any) -> str:
    token = tokens[idx]
    src = str(token.attrGet("src") or "")
    image_source = env.get("image_source")
    if image_source is not None and _is_local(src):
        token.attrSet("src", image_source(src))
    return str(self.image(tokens, idx, options, env))


def to_inline_html(markdown: str, image_source: ImageSource | None = None) -> str:
    """One line of markdown, such as a quiz option, without a wrapping paragraph."""
    return str(_MARKDOWN.renderInline(markdown.strip(), {"image_source": image_source}))


def _front_matter_title(header: str) -> str | None:
    for line in header.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "title" and value.strip():
            return value.strip().strip("\"'")
    return None


_ATTRIBUTES = re.compile(r"\s*\{[^{}]*\}\s*$")
_HEADING = re.compile(r"^(#{1,6} .*?)\s*\{[^{}]*\}\s*$")
_FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})\s*\{?([\w+-]*)[^`]*?\}?\s*$")
_CALLOUT = re.compile(r"^:{3,}\s*\{\.callout-(\w+)([^}]*)\}\s*$")
_CALLOUT_TITLE = re.compile(r'title\s*=\s*"([^"]*)"')


def _strip_attributes(heading: str) -> str:
    """Drop Quarto attributes such as `{.unnumbered}` from a heading."""
    return _ATTRIBUTES.sub("", heading).strip()


def _prepare(markdown: str) -> str:
    """Rewrite the Quarto-only parts into plain markdown: code chunks become
    fenced code with their `#|` options dropped, heading attributes go, and a
    callout's leading heading becomes its title."""
    out: list[str] = []
    lines = markdown.splitlines()
    fence: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if fence is not None:
            if line.strip().startswith(fence):
                fence = None
            elif line.lstrip().startswith("#|"):
                continue
            out.append(line)
            continue
        if match := _FENCE.match(line):
            fence = match.group(2)
            out.append(f"{match.group(1)}{fence}{match.group(3)}")
            continue
        if match := _CALLOUT.match(line):
            kind, attributes = match.groups()
            title = _CALLOUT_TITLE.search(attributes)
            if title is None:
                while i < len(lines) and not lines[i].strip():
                    i += 1
                if i < len(lines) and (heading := re.match(r"^#{1,6} (.*)$", lines[i])):
                    title = heading
                    i += 1
            name = title.group(1) if title else kind.title()
            out.append(f"::: callout {kind} {name}")
            continue
        out.append(_HEADING.sub(r"\1", line))
    return "\n".join(out) + "\n"


_CALLOUT_COLOURS = {
    "note": ("#0374B5", "#F2F8FC"),
    "tip": ("#0B874B", "#F1F9F5"),
    "important": ("#C23C0D", "#FCF4F1"),
    "warning": ("#BF5F00", "#FDF6EE"),
    "caution": ("#BF5F00", "#FDF6EE"),
}


def _render_callout(self: Any, tokens: Sequence[Token], idx: int, _options: Any, _env: Any) -> str:
    token = tokens[idx]
    if token.nesting != 1:
        return "</div>\n"
    _, kind, title = token.info.strip().split(" ", 2)
    border, background = _CALLOUT_COLOURS.get(kind, _CALLOUT_COLOURS["note"])
    return (
        f'<div style="border-left: 4px solid {border}; background: {background}; padding: 8px 12px; margin: 12px 0;">\n'
        f"<p><strong>{html.escape(title)}</strong></p>\n"
    )


def _render_div(self: Any, tokens: Sequence[Token], idx: int, _options: Any, _env: Any) -> str:
    """Other Quarto divs (`::: {.columns}` and the like) keep only their content."""
    return ""


_CODE_STYLE = "background: #f8f8f8; padding: 8px 12px; border-radius: 4px; overflow-x: auto;"


def _highlight(code: str, language: str, _attributes: Any) -> str:
    try:
        lexer = get_lexer_by_name(language or "text")
    except ClassNotFound:
        lexer = get_lexer_by_name("text")
    spans = highlight(code, lexer, HtmlFormatter(noclasses=True, nowrap=True))
    return f'<pre style="{_CODE_STYLE}"><code>{spans}</code></pre>\n'


_MARKDOWN = MarkdownIt("commonmark", {"highlight": _highlight}).enable("table").use(attrs_plugin)
_MARKDOWN.add_render_rule("image", _render_image)
container_plugin(_MARKDOWN, "callout", validate=lambda params, *_: params.strip().startswith("callout "), render=_render_callout)
container_plugin(_MARKDOWN, "div", validate=lambda params, *_: True, render=_render_div)


class _TextMaker(HTMLParser):
    """Canvas HTML (posts, messages, comments) as plain text."""

    _BLOCKS = {"p", "div", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "table", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0
        self._href: list[str | None] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in self._BLOCKS:
            self.parts.append("\n\n")
        elif tag == "a":
            self._href.append(dict(attrs).get("href"))

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in self._BLOCKS:
            self.parts.append("\n\n")
        elif tag == "a" and self._href:
            href = self._href.pop()
            if href and not href.startswith("#"):
                self.parts.append(f" ({href})")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data.replace("\xa0", " "))


def html_to_text(html_text: str) -> str:
    maker = _TextMaker()
    maker.feed(html_text)
    maker.close()
    text = "".join(maker.parts)
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
