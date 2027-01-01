"""Replay one case: walk forward in time and record the status the officer would have seen.

The no-leak rule is enforced here, not trusted to the provider: a result is used at a step only
if it has a publish date and that date (India time) is on or before the step date.
"""

from __future__ import annotations

import hashlib
import math
import time as time_module
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from offerkavach.backtest import keywords as kw
from offerkavach.backtest.cache import NewsSearcher
from offerkavach.backtest.cases import Case
from offerkavach.backtest.classifier import EvidenceClassifier, search_names
from offerkavach.contracts.domain import SignalType, Status
from offerkavach.contracts.ports import ProviderError, SearchResult
from offerkavach.services.rules import RuleEvidence, evaluate

IST = timezone(timedelta(hours=5, minutes=30), "IST")
WARNING_STATUSES = (Status.ASK_HR, Status.PREPARE_BACKUP)
MAX_RETRY_WAIT_SECONDS = 3600  # an hour between tries is already far more than a replay needs


@dataclass(frozen=True)
class ReplayConfig:
    step_days: int = 7
    honoured_grace_days: int = 60  # honoured cases are watched this long after hiring closes
    window_days: int = 90  # same meaning as RULES_WINDOW_DAYS
    min_coverage: int = 3  # same meaning as RULES_MIN_COVERAGE
    limit: int = 10  # results asked for per search
    retries: int = 2  # for retryable provider errors
    retry_wait_seconds: float = 2.0

    def __post_init__(self) -> None:
        if self.step_days < 1:
            raise ValueError("step_days must be at least 1")
        if self.honoured_grace_days < 0:
            raise ValueError("honoured_grace_days must not be negative")
        if self.window_days < 1 or self.limit < 1:
            raise ValueError("window_days and limit must be at least 1")
        if self.min_coverage < 0:
            raise ValueError("min_coverage must not be negative")
        # Said the positive way round: NaN fails every comparison, so `retries < 0` would let
        # it through, and then `attempt >= retries` would never stop the retry loop.
        if isinstance(self.retries, bool) or not isinstance(self.retries, int) or self.retries < 0:
            raise ValueError("retries must be a whole number and must not be negative")
        wait = self.retry_wait_seconds
        if isinstance(wait, bool) or not isinstance(wait, int | float):
            raise ValueError("retry_wait_seconds must be a number")
        try:
            usable = math.isfinite(wait) and wait >= 0
        except OverflowError:  # a whole number too large to be a float, which isfinite needs
            usable = False
        # The limit keeps `time.sleep(wait * attempt)` inside what it accepts; past it, sleep
        # raises OverflowError in the middle of a run.
        if not usable or wait > MAX_RETRY_WAIT_SECONDS:
            raise ValueError(
                "retry_wait_seconds must be finite, must not be negative and must be at most "
                f"{MAX_RETRY_WAIT_SECONDS}"
            )


@dataclass(frozen=True)
class Search:
    step: date
    since: date
    until: date  # always equal to `step`
    query: str


@dataclass(frozen=True)
class EvidenceRecord:
    id: str
    company: str
    url: str
    title: str
    snippet: str
    source_name: str
    published_at: datetime
    first_seen_step: date
    query: str
    signal_type: SignalType
    supports_risk: bool
    classifier_reason: str


@dataclass(frozen=True)
class StepStatus:
    step: date
    status: Status
    reason: str
    evidence_ids: tuple[str, ...]


@dataclass
class CaseResult:
    case: Case
    walk_end: date
    timeline: list[StepStatus] = field(default_factory=list)
    evidence: list[EvidenceRecord] = field(default_factory=list)
    searches: int = 0
    dropped_later: int = 0  # published after the step date: the provider ignored `until`
    dropped_undated: int = 0
    dropped_other_company: int = 0
    error: str | None = None

    def first(self, *statuses: Status) -> StepStatus | None:
        return next((s for s in self.timeline if s.status in statuses), None)

    @property
    def first_ask_hr(self) -> StepStatus | None:
        return self.first(Status.ASK_HR)

    @property
    def first_prepare_backup(self) -> StepStatus | None:
        return self.first(Status.PREPARE_BACKUP)

    @property
    def first_warning(self) -> StepStatus | None:
        """First amber or red, whichever came first."""
        return self.first(*WARNING_STATUSES)

    def lead_days(self, step: StepStatus | None) -> int | None:
        """Days from a warning to the day students were told. None without both dates."""
        if step is None or self.case.told_date is None:
            return None
        return (self.case.told_date - step.step).days

    def before_hiring_close(self, step: StepStatus | None) -> bool:
        return step is not None and step.step < self.case.hiring_close_date

    def evidence_for(self, step: StepStatus | None) -> list[EvidenceRecord]:
        if step is None:
            return []
        wanted = set(step.evidence_ids)
        return sorted((e for e in self.evidence if e.id in wanted), key=_published_utc)

    @property
    def final_status(self) -> Status | None:
        return self.timeline[-1].status if self.timeline else None


def _published_utc(record: EvidenceRecord) -> datetime:
    """Sort key. A provider may mix naive and aware times; naive ones are read as UTC."""
    published = record.published_at
    return published.replace(tzinfo=UTC) if published.tzinfo is None else published


def walk_end(case: Case, config: ReplayConfig) -> date:
    """Last day replayed.

    Bad cases stop the day before students were told: news from the day itself is usually the
    cancellation being reported, which is no warning. Honoured cases run past the end of hiring.
    """
    if case.told_date is not None:
        return case.told_date - timedelta(days=1)
    return case.hiring_close_date + timedelta(days=config.honoured_grace_days)


def step_dates(start: date, end: date, step_days: int) -> list[date]:
    """start, start+step, ... and always `end` itself, so the last days are never skipped."""
    if end < start:
        return [start]
    steps = []
    current = start
    while current <= end:
        steps.append(current)
        current += timedelta(days=step_days)
    if steps[-1] != end:
        steps.append(end)
    return steps


def build_queries(case: Case) -> list[str]:
    """One query per name per topic, e.g. `"Example Grocer" layoffs India`.

    Legal suffixes are dropped ("Example Grocer Pvt Ltd" is searched as "Example Grocer"),
    because a quoted legal name misses most press coverage.
    """
    return [
        f'"{name}" {topic} {kw.QUERY_REGION}'
        for name in search_names(case.names)
        for topic in kw.QUERY_TOPICS
    ]


def plan_searches(case: Case, config: ReplayConfig) -> list[Search]:
    """Every search the replay will make, in order.

    The first step looks back one rules window, because on offer day the officer would already
    see recent news. Each later step asks only for the days since the step before it; evidence
    accumulates, as it does in the product.
    """
    queries = build_queries(case)
    searches: list[Search] = []
    previous: date | None = None
    for step in step_dates(case.offer_date, walk_end(case, config), config.step_days):
        since = (
            step - timedelta(days=config.window_days)
            if previous is None
            else previous + timedelta(days=1)
        )
        searches.extend(Search(step, since, step, q) for q in queries)
        previous = step
    return searches


def published_day(result: SearchResult) -> date | None:
    """The India calendar day an article appeared. Naive times are read as UTC, like the rules."""
    if result.published_at is None:
        return None
    published = result.published_at
    if published.tzinfo is None:
        published = published.replace(tzinfo=UTC)
    return published.astimezone(IST).date()


def usable(result: SearchResult, step: date) -> bool:
    """The no-leak rule. Undated results are refused: they cannot be shown to be early enough."""
    day = published_day(result)
    return day is not None and day <= step


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = urlencode(
        [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")]
    )
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), query, "")
    )


def evidence_id(url: str) -> str:
    return "e" + hashlib.sha1(canonical_url(url).encode()).hexdigest()[:10]


def replay_case(
    case: Case,
    provider: NewsSearcher,
    classifier: EvidenceClassifier,
    config: ReplayConfig | None = None,
    *,
    sleep: Callable[[float], None] = time_module.sleep,
) -> CaseResult:
    config = config or ReplayConfig()
    result = CaseResult(case=case, walk_end=walk_end(case, config))
    searches = plan_searches(case, config)
    kept: dict[str, EvidenceRecord] = {}
    other_company: set[str] = set()

    for step in dict.fromkeys(s.step for s in searches):
        for search in (s for s in searches if s.step == step):
            try:
                found = _search(provider, search, config, sleep)
            except ProviderError as exc:
                result.error = f"search failed at step {step.isoformat()}: {exc}"
                result.evidence = list(kept.values())
                return result
            result.searches += 1
            for item in found:
                day = published_day(item)
                if day is None:
                    result.dropped_undated += 1
                    continue
                if day > step:
                    result.dropped_later += 1
                    continue
                key = canonical_url(item.url)
                if key in kept or key in other_company:
                    continue
                verdict = classifier.classify(item, company=case.company, aliases=case.aliases)
                if not verdict.relevant:
                    other_company.add(key)
                    result.dropped_other_company += 1
                    continue
                kept[key] = EvidenceRecord(
                    id=evidence_id(item.url),
                    company=case.company,
                    url=item.url,
                    title=item.title,
                    snippet=item.snippet,
                    source_name=item.source_name,
                    published_at=item.published_at,  # type: ignore[arg-type]  # day is not None
                    first_seen_step=step,
                    query=search.query,
                    signal_type=verdict.signal_type,
                    supports_risk=verdict.supports_risk,
                    classifier_reason=verdict.reason,
                )

        outcome = evaluate(
            _rule_evidence(kept.values()),
            now=datetime.combine(step, time.max, tzinfo=IST),
            window_days=config.window_days,
            min_coverage=config.min_coverage,
        )
        result.timeline.append(
            StepStatus(step, outcome.status, outcome.reason, outcome.evidence_ids)
        )

    result.evidence = list(kept.values())
    return result


def _rule_evidence(records: Iterable[EvidenceRecord]) -> list[RuleEvidence]:
    return [
        RuleEvidence(
            id=r.id,
            signal_type=r.signal_type,
            url=r.url,
            supports_risk=r.supports_risk,
            captured_at=r.published_at,  # the article's publish date is the evidence date
        )
        for r in records
    ]


def _search(
    provider: NewsSearcher, search: Search, config: ReplayConfig, sleep: Callable[[float], None]
) -> list[SearchResult]:
    attempt = 0
    while True:
        try:
            return provider.search_news(
                search.query, since=search.since, until=search.until, limit=config.limit
            )
        except ProviderError as exc:
            if not exc.retryable or attempt >= config.retries:
                raise
            attempt += 1
            sleep(config.retry_wait_seconds * attempt)
