"""Rules every adapter shares, so they cannot drift apart."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

# `since` and `until` are calendar days in India, where the colleges are. The backtest reads
# publish dates the same way, so an article it is shown is never "tomorrow" by its own clock.
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def day_start(day: date) -> datetime:
    """First instant of an India calendar day."""
    return datetime(day.year, day.month, day.day, tzinfo=IST)


def published_day(published_at: datetime) -> date:
    """India calendar day of a publish time. Naive times are read as UTC."""
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=UTC)
    return published_at.astimezone(IST).date()


def in_date_window(published_at: datetime | None, since: date | None, until: date | None) -> bool:
    """The `search_news` date rule: both bounds are inclusive India calendar days.

    A result with no date is dropped whenever `until` is set, because it cannot be shown to be
    old enough (the backtest must not see later news).
    """
    if published_at is None:
        return until is None
    day = published_day(published_at)
    if since is not None and day < since:
        return False
    return not (until is not None and day > until)
