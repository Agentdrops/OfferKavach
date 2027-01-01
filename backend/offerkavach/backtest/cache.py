"""Disk cache for news searches, keyed by provider, query, date range and limit.

Real searches cost money; a rerun with the same case list and step size makes no calls.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from typing import Protocol

from offerkavach.contracts.ports import SearchResult


class NewsSearcher(Protocol):
    """The one provider method the backtest uses. Any `WebIntelProvider` satisfies it."""

    def search_news(
        self,
        query: str,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int = 10,
    ) -> list[SearchResult]: ...


class CachedNews:
    """Wraps a provider. `enabled=False` bypasses the cache: nothing is read or written."""

    def __init__(
        self,
        inner: NewsSearcher,
        cache_dir: str | Path,
        *,
        provider_name: str,
        enabled: bool = True,
    ) -> None:
        self.inner = inner
        self.cache_dir = Path(cache_dir)
        self.provider_name = provider_name
        self.enabled = enabled
        self.hits = 0
        self.calls = 0  # calls that reached the provider

    def _path(self, query: str, since: date | None, until: date | None, limit: int) -> Path:
        key = json.dumps(
            {
                "provider": self.provider_name,
                "query": query,
                "since": since.isoformat() if since else None,
                "until": until.isoformat() if until else None,
                "limit": limit,
            },
            sort_keys=True,
        )
        return self.cache_dir / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")

    def is_cached(
        self, query: str, *, since: date | None = None, until: date | None = None, limit: int = 10
    ) -> bool:
        """True only when `search_news` would answer from disk without calling the provider."""
        return self.enabled and _read(self._path(query, since, until, limit)) is not None

    def search_news(
        self,
        query: str,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        path = self._path(query, since, until, limit)
        if self.enabled:
            stored = _read(path)
            if stored is not None:
                self.hits += 1
                return stored
            # no entry, or one that cannot be used: fetch and overwrite it

        results = list(self.inner.search_news(query, since=since, until=until, limit=limit))
        self.calls += 1
        if self.enabled:
            self._write(path, query, since, until, limit, results)
        return results

    def _write(
        self,
        path: Path,
        query: str,
        since: date | None,
        until: date | None,
        limit: int,
        results: list[SearchResult],
    ) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        ignore = self.cache_dir / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
        payload = {
            "provider": self.provider_name,
            "query": query,
            "since": since.isoformat() if since else None,
            "until": until.isoformat() if until else None,
            "limit": limit,
            "results": [_to_json(r) for r in results],
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)


def _to_json(r: SearchResult) -> dict:
    return {
        "title": r.title,
        "url": r.url,
        "snippet": r.snippet,
        "source_name": r.source_name,
        "published_at": r.published_at.isoformat() if r.published_at else None,
    }


def _read(path: Path) -> list[SearchResult] | None:
    """The results stored at `path`, or None when there is no entry or it cannot be used."""
    if not path.is_file():
        return None
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        return [_from_json(r) for r in stored["results"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _from_json(d: dict) -> SearchResult:
    if not isinstance(d, dict) or not isinstance(d["title"], str) or not isinstance(d["url"], str):
        raise TypeError("cache entry is not a search result")
    published = d.get("published_at")
    return SearchResult(
        title=d["title"],
        url=d["url"],
        snippet=d.get("snippet", ""),
        source_name=d.get("source_name", ""),
        published_at=datetime.fromisoformat(published) if published else None,
    )
