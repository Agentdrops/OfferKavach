"""Shared helpers for the backtest tests. No network, no API key, no app provider."""

from __future__ import annotations

from datetime import UTC, date, datetime

from offerkavach.backtest.cases import Case
from offerkavach.contracts.domain import Outcome
from offerkavach.contracts.ports import SearchResult


def article(
    day: str | None,
    title: str,
    url: str,
    snippet: str = "",
    source: str = "Example News",
) -> SearchResult:
    published = datetime.fromisoformat(day).replace(tzinfo=UTC) if day else None
    return SearchResult(
        title=title, url=url, snippet=snippet, source_name=source, published_at=published
    )


class StubNews:
    """In-memory news search. `honour_until=False` imitates a provider that leaks later news."""

    name = "stub"

    def __init__(self, articles: list[SearchResult], *, honour_until: bool = True) -> None:
        self.articles = articles
        self.honour_until = honour_until
        self.calls: list[tuple[str, date | None, date | None, int]] = []

    def search_news(self, query, *, since=None, until=None, limit=10):
        self.calls.append((query, since, until, limit))
        name = query.split('"')[1].lower()
        found = []
        for a in self.articles:
            if name not in f"{a.title} {a.snippet}".lower():
                continue
            if self.honour_until and a.published_at is not None:
                day = a.published_at.date()
                if (until and day > until) or (since and day < since):
                    continue
            found.append(a)
        return found[:limit]


def make_case(
    company: str = "Example Grocer Pvt Ltd",
    outcome: str = "cancelled",
    offer: str = "2024-09-01",
    told: str | None = "2025-03-01",
    close: str = "2025-01-31",
    aliases: tuple[str, ...] = (),
) -> Case:
    return Case(
        row=2,
        company=company,
        outcome=Outcome(outcome),
        offer_date=date.fromisoformat(offer),
        told_date=date.fromisoformat(told) if told else None,
        hiring_close_date=date.fromisoformat(close),
        aliases=aliases,
    )
