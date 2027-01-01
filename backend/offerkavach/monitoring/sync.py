"""Keep provider monitors in step with a college's companies.

Each company with at least one offer gets a `search` monitor on a news query and, when it has a
careers page, a `page` monitor on it. Companies with no offers left lose their monitors.

A monitor is tied to the callback address it was created with. When `PUBLIC_API_BASE_URL`
changes, the next sync replaces every monitor: the new one is created first and the old one is
deleted after it, so there is no gap in coverage.

Only one sync runs per college at a time. Looking a monitor up and creating it are two calls to
the provider, so two syncs side by side would both find nothing and both create one. On Postgres
a sync takes a transaction-level advisory lock on the college first; see `_take_college_lock`.
"""

from __future__ import annotations

import hashlib
import logging
import time

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from offerkavach.config import get_settings
from offerkavach.contracts.ports import (
    MonitorHandle,
    MonitorSpec,
    ProviderError,
    WebIntelProvider,
)
from offerkavach.db.models import Company, Monitor, Offer

logger = logging.getLogger(__name__)

SCHEDULE_HOURS = 24

# How long a sync waits for another sync of the same college before it reports "busy".
LOCK_WAIT_SECONDS = 60.0
LOCK_POLL_SECONDS = 0.5

NEWS_INSTRUCTIONS = (
    "Report only concrete new developments at {name} that could affect campus hires in India: "
    "layoffs or job cuts, a hiring freeze, delayed or deferred onboarding or joining dates, "
    "revoked or withdrawn job offers, or the company shutting down, closing an India office or "
    "running out of funding. Ignore product launches, marketing, opinion pieces, stock price "
    "moves, and news about other companies with similar names."
)

CAREERS_INSTRUCTIONS = (
    "Report when {name} removes most or all open roles, removes graduate, fresher or campus "
    "roles, or adds a notice that hiring is paused, frozen or closed. Ignore routine changes "
    "to individual job listings, dates and page layout."
)


def news_query(company_name: str) -> str:
    """Plain-language news query for one company; also the stored monitor target."""
    name = " ".join(company_name.replace('"', " ").split())
    return (
        f'"{name}" layoffs, hiring freeze, delayed onboarding, revoked job offers '
        "or shutdown in India"
    )


def webhook_url(provider_name: str) -> str:
    base = get_settings().public_api_base_url.rstrip("/")
    return f"{base}/api/v1/webhooks/{provider_name}"


def monitor_name(label: str, company: Company, kind: str, target: str, hook: str) -> str:
    """Name for one monitor: the same every time for the same company, target and callback.

    The key at the end is what lets a sync find a monitor the provider already has, so it must
    change whenever a different monitor is wanted. The company id keeps two colleges that watch
    the same company apart. The company name is cut so the whole name fits a provider's limit.
    """
    digest = hashlib.sha256("\n".join([company.id, kind, target, hook]).encode()).hexdigest()
    return f"{label}: {company.name[:120]} [{company.id}:{digest[:16]}]"


def _desired_specs(company: Company, hook: str) -> list[MonitorSpec]:
    query = news_query(company.name)
    specs = [
        MonitorSpec(
            kind="search",
            target=query,
            name=monitor_name("News", company, "search", query, hook),
            instructions=NEWS_INSTRUCTIONS.format(name=company.name),
            webhook_url=hook,
            schedule_hours=SCHEDULE_HOURS,
        )
    ]
    careers = (company.careers_url or "").strip()
    if careers:
        specs.append(
            MonitorSpec(
                kind="page",
                target=careers,
                name=monitor_name("Careers page", company, "page", careers, hook),
                instructions=CAREERS_INSTRUCTIONS.format(name=company.name),
                webhook_url=hook,
                schedule_hours=SCHEDULE_HOURS,
            )
        )
    return specs


def _obtain(provider: WebIntelProvider, spec: MonitorSpec) -> MonitorHandle:
    """The provider's monitor for `spec`: one it already has under that name, else a new one.

    An earlier create may have succeeded at the provider although its response never reached
    us. Creating again blindly would leave two monitors and send every alert twice, so a
    provider that can look monitors up by name (`find_monitors`, an optional capability that is
    not part of `WebIntelProvider`) is asked first. A found monitor is adopted when its signing
    secret is known. Any other monitor with the name is deleted: a spare copy, or one whose
    secret the provider no longer reveals and whose deliveries could never be verified.

    Limitation: with a provider that has no `find_monitors`, an ambiguous create failure is
    simply tried again on the next sync and can leave a duplicate monitor at the provider.
    """
    finder = getattr(provider, "find_monitors", None)
    adopted: MonitorHandle | None = None
    if callable(finder):
        for handle in finder(spec.name):
            if adopted is None and (handle.webhook_secret or not spec.webhook_url):
                adopted = handle
            else:
                provider.delete_monitor(handle.external_id)
    return adopted or provider.create_monitor(spec)


def college_lock_key(college_id: str) -> int:
    """The advisory lock number for one college's monitor sync (a signed 64-bit integer)."""
    digest = hashlib.sha256(f"offerkavach:monitor-sync:{college_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _take_college_lock(db: Session, college_id: str, wait_seconds: float) -> bool:
    """Make this the only running sync for the college. False if another one did not finish
    within `wait_seconds`.

    The lock belongs to the transaction: Postgres releases it at the caller's commit or
    rollback, and also when the connection is lost, so a crashed worker cannot leave it behind.
    It is therefore held while the provider calls run, which is the point, since those calls
    are what must not overlap. Expect about a second per call; the worst case is every call
    running into its timeout and retries.

    The lock is asked for without blocking and tried again every `LOCK_POLL_SECONDS`, so a
    waiting sync never sits in one endless statement. Each statement under Postgres's default
    READ COMMITTED isolation sees what was committed before it started, so once the lock is
    ours the rows read next include everything the sync before us saved.

    Other databases have no such lock and are not locked: SQLite is only used for tests and
    for single-process local runs.
    """
    if db.get_bind().dialect.name != "postgresql":
        return True
    key = college_lock_key(college_id)
    deadline = time.monotonic() + wait_seconds
    while True:
        if db.scalar(select(func.pg_try_advisory_xact_lock(key))):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(LOCK_POLL_SECONDS)


def sync_monitors(
    db: Session,
    college_id: str,
    provider: WebIntelProvider | None = None,
    *,
    lock_wait_seconds: float = LOCK_WAIT_SECONDS,
) -> dict:
    """Create missing monitors and switch off unwanted ones for one college.

    Safe to run again: a second run with nothing changed creates and removes nothing. Does not
    commit; the caller does. A provider failure on one monitor does not stop the others and is
    not raised: it is listed in `errors` (each with `retryable`), and because every step that
    did succeed is recorded, the caller should commit and then run the sync again later.

    A monitor whose stored callback address is not the current one (or was never stored) is
    replaced: it counts once under `created` and once under `deactivated`. If the replacement
    cannot be created the old monitor is left running.

    One sync per college at a time (Postgres only, see `_take_college_lock`). A sync that
    follows another finds the first one's monitors saved and leaves them alone, so a job that
    was queued twice creates nothing twice. If the other sync is still running after
    `lock_wait_seconds`, nothing is done and `errors` holds one retryable entry with
    `action: "lock"`: this sync must be run again, because the one in progress may have read
    the college's companies before the change that caused this one.

    Returns `{"provider", "companies", "created", "deactivated", "unchanged", "errors"}`.
    """
    if provider is None:
        from offerkavach.providers.factory import get_provider

        provider = get_provider()
    hook = webhook_url(provider.name)
    result: dict = {
        "provider": provider.name,
        "companies": 0,
        "created": 0,
        "deactivated": 0,
        "unchanged": 0,
        "errors": [],
    }

    if not _take_college_lock(db, college_id, lock_wait_seconds):
        message = f"another monitor sync for college {college_id} is still running"
        logger.warning("%s; this one did nothing and should be run again", message)
        result["errors"].append(
            {
                "company_id": None,
                "kind": None,
                "action": "lock",
                "message": message,
                "retryable": True,
            }
        )
        return result

    has_offers = exists().where(Offer.company_id == Company.id)
    # `populate_existing`: rows this session loaded before it waited for the lock are read
    # again, not taken from memory.
    rows = db.execute(
        select(Company, has_offers)
        .where(Company.college_id == college_id)
        .order_by(Company.id)
        .execution_options(populate_existing=True)
    ).all()
    for company, wanted in rows:
        result["companies"] += 1
        specs = _desired_specs(company, hook) if wanted else []
        desired = {(spec.kind, spec.target): spec for spec in specs}
        active = db.scalars(
            select(Monitor)
            .where(
                Monitor.company_id == company.id,
                Monitor.provider == provider.name,
                Monitor.active.is_(True),
            )
            .execution_options(populate_existing=True)
        ).all()

        # One monitor per wanted target that already calls the current address is kept.
        kept: dict[tuple[str, str], Monitor] = {}
        for monitor in active:
            key = (monitor.kind, monitor.target)
            if key in desired and key not in kept and monitor.webhook_url == hook:
                kept[key] = monitor
                result["unchanged"] += 1

        # Every other monitor goes: now if nothing has to take its place, otherwise only once
        # its replacement exists.
        outdated: dict[tuple[str, str], list[Monitor]] = {}
        for monitor in active:
            key = (monitor.kind, monitor.target)
            if kept.get(key) is monitor:
                continue
            if key in desired and key not in kept:
                outdated.setdefault(key, []).append(monitor)
            else:
                _remove(provider, monitor, company, result)

        for key, spec in desired.items():
            if key in kept:
                continue
            try:
                handle = _obtain(provider, spec)
            except ProviderError as exc:
                # The monitor may exist at the provider all the same; see `_obtain`.
                _record(result, company, spec.kind, "create", exc)
                continue
            # A provider may hand back an id we already hold (an inactive row): reuse that row.
            monitor = db.scalars(
                select(Monitor).where(
                    Monitor.provider == provider.name, Monitor.external_id == handle.external_id
                )
            ).first()
            if monitor is None:
                monitor = Monitor(provider=provider.name, external_id=handle.external_id)
                db.add(monitor)
            monitor.company_id = company.id
            monitor.kind = spec.kind
            monitor.target = spec.target
            monitor.webhook_secret = handle.webhook_secret
            monitor.webhook_url = spec.webhook_url
            monitor.active = True
            result["created"] += 1
            for old in outdated.get(key, []):
                if old is not monitor:
                    _remove(provider, old, company, result)
    db.flush()
    return result


def _remove(provider: WebIntelProvider, monitor: Monitor, company: Company, result: dict) -> None:
    """Delete at the provider, then switch the row off. A failure leaves it active for a retry."""
    try:
        provider.delete_monitor(monitor.external_id)
    except ProviderError as exc:
        _record(result, company, monitor.kind, "delete", exc)
        return
    monitor.active = False
    result["deactivated"] += 1


def _record(result: dict, company: Company, kind: str, action: str, exc: ProviderError) -> None:
    logger.warning("monitor %s failed for company %s (%s): %s", action, company.id, kind, exc)
    result["errors"].append(
        {
            "company_id": company.id,
            "kind": kind,
            "action": action,
            "message": str(exc),
            "retryable": exc.retryable,
        }
    )
