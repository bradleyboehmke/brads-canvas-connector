"""Wording shared by the command output and the reports."""


def plural(count: int, noun: str, many: str | None = None) -> str:
    """``1 submission``, ``2 submissions``; ``many`` for an irregular plural."""
    return f"{count} {noun}" if count == 1 else f"{count} {many or noun + 's'}"
