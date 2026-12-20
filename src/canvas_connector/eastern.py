"""How reports write dates and times: in Eastern time, as UC's Canvas shows them."""

from __future__ import annotations

from datetime import date, datetime

from canvas_connector.courses import EASTERN


def day(moment: datetime | date) -> str:
    """``Mon Jan 25``."""
    if isinstance(moment, datetime):
        moment = moment.astimezone(EASTERN)
    return f"{moment:%a %b} {moment.day}"


def day_time(moment: datetime) -> str:
    """``Mon Jan 25 9:00 AM``."""
    local = moment.astimezone(EASTERN)
    return f"{day(local)} {local.hour % 12 or 12}:{local:%M %p}"


def stamp(moment: datetime) -> str:
    """``Mon Jan 25, 2027 9:00 AM ET``: when a report was run."""
    local = moment.astimezone(EASTERN)
    return f"{day(local)}, {local.year} {local.hour % 12 or 12}:{local:%M %p} ET"

