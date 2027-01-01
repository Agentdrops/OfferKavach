"""Context.dev adapter for `WebIntelProvider`.

Every Context.dev detail (paths, field names, headers, signature scheme) stays in this file.
Written against the public docs and OpenAPI spec (docs.context.dev, January 2027):

- `POST /v1/news/search`   news, with a server-side publish-date range in epoch milliseconds
- `POST /v1/search`        web search (`index.id = "web"`)
- `POST /v1/web/scrape`    page to Markdown (`formats.markdown`)
- `POST /v1/monitors`      page, sitemap and search monitors; the response carries `webhook.secret`
- `GET /v1/monitors`       list monitors, filtered by tag; used to find one by name
- `DELETE /v1/monitors/{id}`
- webhooks: `X-Context-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">`,
  event name in `event` (`change.detected`, `run.completed`), stable event id in `id`.
"""

from __future__ import annotations

import hashlib
import json
import random
import time
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from offerkavach.contracts.ports import (
    ChangeNotification,
    MonitorHandle,
    MonitorSpec,
    ProviderError,
    ScrapedPage,
    SearchResult,
)
from offerkavach.providers import signing
from offerkavach.providers.common import day_start, in_date_window

SIGNATURE_HEADER = "X-Context-Signature"
EVENT_ID_HEADER = "X-Context-Id"
CHANGE_EVENT = "change.detected"

# The statuses the provider's error guide says to retry: 429 after `Retry-After`, 500, 502 and
# 503 "a few times, waiting longer each time", and timeouts (408, 504). The rest of the 5xx range
# is left out on purpose: 501 and 505 say the request itself can never work, so repeating it only
# spends time and rate limit.
_RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})
_MAX_PAGE_SIZE = 100  # documented maximum for `limit` on search endpoints
_MAX_NEWS_PAGES = 3
# Safety stop for the monitor listing, far above anything one name can have. Reaching it is an
# error, never a quiet cut: a partial list would leave the unseen duplicates running.
_MAX_MONITOR_PAGES = 50
_MAX_RETRY_AFTER_SECONDS = 30.0
_MAX_BACKOFF_SECONDS = 8.0


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _host(url: str) -> str:
    host = urlsplit(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


def _epoch_ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _name_tag(name: str) -> str:
    """Tag put on every monitor we create, so one can be found again by its name.

    The list endpoint filters by tag exactly, while its name search matches word prefixes.
    """
    return f"name-{hashlib.sha256(name.encode()).hexdigest()[:32]}"


class ContextDevProvider:
    name = "contextdev"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.context.dev",
        *,
        timeout_seconds: float = 30.0,
        scrape_timeout_seconds: float = 60.0,
        scrape_max_age_ms: int = 3_600_000,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
        webhook_tolerance_seconds: int = signing.DEFAULT_TOLERANCE_SECONDS,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        if not api_key:
            raise ProviderError("CONTEXTDEV_API_KEY is not set", retryable=False)
        root = base_url.rstrip("/")
        self._base_url = root if root.endswith("/v1") else f"{root}/v1"
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._scrape_timeout = scrape_timeout_seconds
        self._scrape_max_age_ms = scrape_max_age_ms
        self._max_retries = max(0, max_retries)
        self._backoff = backoff_seconds
        self._tolerance = webhook_tolerance_seconds
        self._client = client or httpx.Client()
        self._sleep = sleep
        self._now = now

    # ---------- HTTP ----------

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict | None = None,
        params: dict[str, str | int] | None = None,
        timeout: float | None = None,
        safe_to_repeat: bool = True,
        ok_statuses: frozenset[int] = frozenset(),
    ) -> dict:
        """Call the API with bounded retries.

        `safe_to_repeat=False` is for calls that create something and have no idempotency key:
        they are repeated only when the request provably did not run (429, or no connection).
        """
        url = f"{self._base_url}{path}"
        label = f"contextdev {method} {path}"
        read_timeout = timeout or self._timeout
        attempt = 0
        while True:
            last_try = attempt >= self._max_retries
            try:
                response = self._client.request(
                    method,
                    url,
                    json=body,
                    params=params,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    timeout=httpx.Timeout(read_timeout, connect=min(10.0, read_timeout)),
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                if last_try:
                    raise ProviderError(f"{label}: could not connect", retryable=True) from exc
                self._sleep(self._delay(attempt, None))
                attempt += 1
                continue
            except httpx.HTTPError as exc:
                if last_try or not safe_to_repeat:
                    raise ProviderError(f"{label}: {type(exc).__name__}", retryable=True) from exc
                self._sleep(self._delay(attempt, None))
                attempt += 1
                continue

            status = response.status_code
            if 200 <= status < 300 or status in ok_statuses:
                return self._json(response, label) if 200 <= status < 300 else {}
            retryable = status in _RETRYABLE_STATUS
            may_repeat = retryable and (safe_to_repeat or status == 429)
            if may_repeat and not last_try:
                self._sleep(self._delay(attempt, response.headers.get("Retry-After")))
                attempt += 1
                continue
            raise ProviderError(self._error_text(response, label), retryable=retryable)

    def _delay(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(max(float(retry_after), 0.0), _MAX_RETRY_AFTER_SECONDS)
            except ValueError:
                pass
        base = min(self._backoff * (2**attempt), _MAX_BACKOFF_SECONDS)
        return base + random.uniform(0, base / 4)

    @staticmethod
    def _json(response: httpx.Response, label: str) -> dict:
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(f"{label}: response was not JSON", retryable=True) from exc
        if not isinstance(data, dict):
            raise ProviderError(f"{label}: unexpected response shape", retryable=False)
        return data

    @staticmethod
    def _error_text(response: httpx.Response, label: str) -> str:
        code, message = "", ""
        try:
            data = response.json()
        except ValueError:
            data = None
        if isinstance(data, dict):
            code = str(data.get("error_code") or "")
            raw = data.get("message")
            # validation errors return a list of issues instead of a string
            message = raw if isinstance(raw, str) else json.dumps(raw) if raw else ""
        detail = " ".join(part for part in (code, message[:300]) if part)
        text = f"{label} failed with HTTP {response.status_code}"
        return f"{text}: {detail}" if detail else text

    # ---------- search ----------

    def search_news(
        self,
        query: str,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        if limit <= 0 or (since and until and since > until):
            return []
        body: dict[str, Any] = {
            "searchBy": {"type": "natural_language", "query": query[:1000]},
            "limit": min(limit, _MAX_PAGE_SIZE),
        }
        date_range: dict[str, int] = {}
        if since is not None:
            date_range["from"] = _epoch_ms(day_start(since))
        if until is not None:
            # `to` is inclusive: the last millisecond of the `until` day
            date_range["to"] = _epoch_ms(day_start(until) + timedelta(days=1)) - 1
        if date_range:
            body["filterBy"] = {"date": date_range}

        results: list[SearchResult] = []
        seen: set[str] = set()
        for _ in range(_MAX_NEWS_PAGES):
            data = self._request("POST", "/news/search", body=body)
            for item in data.get("data") or []:
                result = self._news_result(item)
                if result is None or result.url in seen:
                    continue
                # The server filters by date; filter again here so a provider-side change or bug
                # can never leak news from after `until`.
                if not in_date_window(result.published_at, since, until):
                    continue
                seen.add(result.url)
                results.append(result)
                if len(results) >= limit:
                    return results
            cursor = data.get("next_cursor")
            if not data.get("has_more") or not cursor:
                break
            body = {**body, "cursor": cursor}
        return results

    @staticmethod
    def _news_result(item: Any) -> SearchResult | None:
        if not isinstance(item, dict) or not item.get("url"):
            return None
        source = item.get("source") if isinstance(item.get("source"), dict) else {}
        url = str(item["url"])
        return SearchResult(
            title=str(item.get("title") or ""),
            url=url,
            snippet=str(item.get("description") or ""),
            source_name=str(source.get("name") or source.get("domain") or _host(url)),
            published_at=_parse_datetime(item.get("published_at")),
        )

    def search_web(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        if limit <= 0:
            return []
        body = {
            "query": query[:500],
            "index": {"id": "web"},
            "limit": min(limit, _MAX_PAGE_SIZE),
        }
        data = self._request("POST", "/search", body=body)
        results: list[SearchResult] = []
        for item in data.get("results") or []:
            if not isinstance(item, dict) or not item.get("url"):
                continue
            url = str(item["url"])
            results.append(
                SearchResult(
                    title=str(item.get("title") or ""),
                    url=url,
                    snippet=str(item.get("description") or ""),
                    source_name=_host(url),
                    published_at=_parse_datetime(item.get("published_at")),
                )
            )
        return results[:limit]

    # ---------- scrape ----------

    def scrape(self, url: str) -> ScrapedPage:
        deadline_ms = int(self._scrape_timeout * 1000)
        body = {
            "url": url,
            "formats": {"markdown": True},
            "maxAgeMs": self._scrape_max_age_ms,
            "timeoutOpts": {"milliseconds": deadline_ms, "behavior": "fail"},
        }
        data = self._request("POST", "/web/scrape", body=body, timeout=self._scrape_timeout + 15)
        markdown = data.get("markdown") if isinstance(data.get("markdown"), dict) else {}
        if not markdown.get("success") or not isinstance(markdown.get("data"), str):
            # each output reports its own success inside a 200 response
            code = str(markdown.get("error_code") or "NO_MARKDOWN")
            message = str(markdown.get("message") or "")[:300]
            raise ProviderError(
                f"contextdev scrape failed for {url}: {code} {message}".strip(),
                retryable=code == "REQUEST_TIMEOUT",
            )
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        cache = data.get("cache_metadata") if isinstance(data.get("cache_metadata"), dict) else {}
        age_ms = cache.get("age_ms") if isinstance(cache.get("age_ms"), int) else 0
        return ScrapedPage(
            url=str(data.get("url") or url),
            title=str(metadata.get("title") or ""),
            markdown=markdown["data"],
            fetched_at=self._now() - timedelta(milliseconds=age_ms),
        )

    # ---------- monitors ----------

    def create_monitor(self, spec: MonitorSpec) -> MonitorHandle:
        target: dict[str, Any]
        if spec.kind == "search":
            target = {"type": "search", "query": spec.target[:500]}
            if spec.instructions:
                target["instructions"] = spec.instructions[:2000]
        elif spec.kind == "page":
            target = {"type": "page", "url": spec.target}
            if spec.instructions:
                target["instructions"] = spec.instructions[:2000]
        elif spec.kind == "sitemap":
            target = {"type": "sitemap", "url": spec.target}  # sitemaps take no instructions
        else:
            raise ProviderError(f"contextdev does not support monitor kind {spec.kind!r}")
        name = spec.name[:200]
        body: dict[str, Any] = {
            "name": name,
            "tags": [_name_tag(name)],
            "target": target,
            "schedule": {
                "type": "interval",
                "frequency": max(1, spec.schedule_hours),
                "unit": "hours",
            },
        }
        if spec.webhook_url:
            # `retry: {}` turns on the default retry schedule; without it delivery is best effort.
            body["webhook"] = {"url": spec.webhook_url, "events": [CHANGE_EVENT], "retry": {}}
        # No idempotency key exists for this endpoint, so an ambiguous failure is not repeated
        # here: a blind repeat could leave two monitors running. The caller can look for the
        # monitor with `find_monitors` before it creates again.
        data = self._request("POST", "/monitors", body=body, safe_to_repeat=False)
        external_id = data.get("id")
        if not isinstance(external_id, str) or not external_id:
            raise ProviderError("contextdev POST /monitors: response had no monitor id")
        webhook = data.get("webhook") if isinstance(data.get("webhook"), dict) else {}
        secret = webhook.get("secret")
        if not isinstance(secret, str) or not secret:
            secret = None
        if spec.webhook_url and secret is None:
            # Without the secret no delivery can be verified, so the monitor is useless. The
            # secret is only returned to keys with full access or `monitors:write`.
            # If the delete failed for a passing reason the error stays retryable: the caller's
            # next attempt finds the leftover by name (`find_monitors`) and deletes it. Marked
            # permanent, nothing would come back for it and it would keep running.
            retryable = False
            try:
                self.delete_monitor(external_id)
                note = "the monitor was deleted again"
            except ProviderError as exc:
                retryable = exc.retryable
                note = f"monitor {external_id} could not be deleted and is left behind ({exc})"
            raise ProviderError(
                f"contextdev POST /monitors: response had no webhook secret; {note}",
                retryable=retryable,
            )
        return MonitorHandle(external_id=external_id, webhook_secret=secret)

    def find_monitors(self, name: str) -> list[MonitorHandle]:
        """Monitors this adapter created with exactly this name, newest first.

        Not part of `WebIntelProvider`: monitor sync looks for it and uses it to avoid creating
        a second monitor after a create whose outcome was unknown. A handle has no secret when
        the API did not return one.

        The list is complete or the call fails: every page is read, and a listing that does not
        end (more than `_MAX_MONITOR_PAGES` pages, or a cursor that comes round again) raises a
        `ProviderError`. The caller deletes every match but one, so a list cut short would
        leave the rest running with nothing to say so.

        A page that promises more without a usable cursor (missing, or one already followed) is
        a bad answer to one request, like a success that is not JSON, so the error is retryable:
        the listing is read again from the start on the job's next delivery, and a provider
        that keeps answering that way uses up the job's few deliveries and no more. Reaching the
        page limit is not retryable. Every page was a good answer, so a second read would make
        the same `_MAX_MONITOR_PAGES` requests and stop at the same place; that many monitors
        under one name needs a person to look at the account.
        """
        wanted = name[:200]
        params: dict[str, str | int] = {"tags": _name_tag(wanted), "limit": _MAX_PAGE_SIZE}
        found: list[MonitorHandle] = []
        cursors: set[str] = set()
        for _ in range(_MAX_MONITOR_PAGES):
            data = self._request("GET", "/monitors", params=params)
            for item in data.get("data") or []:
                if not isinstance(item, dict) or item.get("name") != wanted:
                    continue
                external_id = item.get("id")
                if not isinstance(external_id, str) or not external_id:
                    continue
                webhook = item.get("webhook") if isinstance(item.get("webhook"), dict) else {}
                secret = webhook.get("secret")
                found.append(
                    MonitorHandle(
                        external_id=external_id,
                        webhook_secret=secret if isinstance(secret, str) and secret else None,
                    )
                )
            if not data.get("has_more"):
                return found
            cursor = data.get("next_cursor")
            if not isinstance(cursor, str) or not cursor or cursor in cursors:
                raise ProviderError(
                    "contextdev GET /monitors: more monitors are reported but the cursor to "
                    "reach them is missing or repeated",
                    retryable=True,
                )
            cursors.add(cursor)
            params = {**params, "cursor": cursor}
        raise ProviderError(
            f"contextdev GET /monitors: the list for {wanted!r} did not end within "
            f"{_MAX_MONITOR_PAGES} pages"
        )

    def delete_monitor(self, external_id: str) -> None:
        # 404 means it is already gone, which is the state the caller wants.
        self._request(
            "DELETE", f"/monitors/{quote(external_id, safe='')}", ok_statuses=frozenset({404})
        )

    # ---------- webhooks ----------

    def verify_webhook(self, headers: Mapping[str, str], body: bytes, secret: str) -> bool:
        return signing.verify(
            signing.get_header(headers, SIGNATURE_HEADER),
            body,
            secret,
            now=self._now().timestamp(),
            tolerance_seconds=self._tolerance,
        )

    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> ChangeNotification | None:
        """Normalise a delivery. Raises a non-retryable `ProviderError` for a malformed body."""
        try:
            payload = json.loads(body)
        except ValueError as exc:
            raise ProviderError("contextdev webhook: body is not JSON") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("event"), str):
            raise ProviderError("contextdev webhook: missing event")
        if payload["event"] != CHANGE_EVENT:
            return None  # run.completed heartbeats, batch events
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        change = data.get("change") if isinstance(data.get("change"), dict) else None
        event_id = payload.get("id")
        if change is None or not isinstance(event_id, str) or not event_id:
            raise ProviderError("contextdev webhook: change event without id or change")
        monitor_id = change.get("monitor_id")
        if not isinstance(monitor_id, str) or not monitor_id:
            raise ProviderError("contextdev webhook: change without monitor_id")
        header_id = signing.get_header(headers, EVENT_ID_HEADER)
        if header_id is not None and header_id != event_id:
            # only the body is signed, so the body id is the one to trust; a mismatch is bogus
            raise ProviderError("contextdev webhook: event id header does not match body")
        title = str(change.get("title") or "").strip()
        summary = str(change.get("summary") or "").strip()
        url = change.get("url")
        return ChangeNotification(
            external_event_id=event_id,
            monitor_external_id=monitor_id,
            summary=f"{title}: {summary}" if title and summary else (summary or title),
            url=url if isinstance(url, str) and url else None,
            detected_at=_parse_datetime(change.get("detected_at"))
            or _parse_datetime(payload.get("created_at")),
            raw=payload,
        )
