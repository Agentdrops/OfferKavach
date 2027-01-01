"""Keep provider monitors in step with a college's companies.

Each company with at least one offer gets a `search` monitor on a news query and, when it has a
careers page, a `page` monitor on it. Companies with no offers left lose their monitors.
"""

from __future__ import annotations

import logging

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from offerkavach.config import get_settings
from offerkavach.contracts.ports import MonitorSpec, ProviderError, WebIntelProvider
from offerkavach.db.models import Company, Monitor, Offer

logger = logging.getLogger(__name__)

SCHEDULE_HOURS = 24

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


def _desired_specs(company: Company, hook: str) -> list[MonitorSpec]:
    # The company id is in the name so two colleges watching the same company get two monitors.
    specs = [
        MonitorSpec(
            kind="search",
            target=news_query(company.name),
            name=f"News: {company.name} [{company.id}]",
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
                name=f"Careers page: {company.name} [{company.id}]",
                instructions=CAREERS_INSTRUCTIONS.format(name=company.name),
                webhook_url=hook,
                schedule_hours=SCHEDULE_HOURS,
            )
        )
    return specs


def sync_monitors(db: Session, college_id: str, provider: WebIntelProvider | None = None) -> dict:
    """Create missing monitors and switch off unwanted ones for one college.

    Safe to run again: a second run with nothing changed creates and removes nothing. Does not
    commit; the caller does. A provider failure on one monitor does not stop the others and is
    not raised: it is listed in `errors` (each with `retryable`), and because every step that
    did succeed is recorded, the caller should commit and then run the sync again later.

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

    has_offers = exists().where(Offer.company_id == Company.id)
    rows = db.execute(
        select(Company, has_offers).where(Company.college_id == college_id).order_by(Company.id)
    ).all()
    for company, wanted in rows:
        result["companies"] += 1
        specs = _desired_specs(company, hook) if wanted else []
        desired = {(spec.kind, spec.target): spec for spec in specs}
        active = db.scalars(
            select(Monitor).where(
                Monitor.company_id == company.id,
                Monitor.provider == provider.name,
                Monitor.active.is_(True),
            )
        ).all()

        kept: set[tuple[str, str]] = set()
        for monitor in active:
            key = (monitor.kind, monitor.target)
            if key in desired and key not in kept:
                kept.add(key)
                result["unchanged"] += 1
                continue
            try:
                provider.delete_monitor(monitor.external_id)
            except ProviderError as exc:
                _record(result, company, monitor.kind, "delete", exc)
                continue
            monitor.active = False
            result["deactivated"] += 1

        for key, spec in desired.items():
            if key in kept:
                continue
            try:
                handle = provider.create_monitor(spec)
            except ProviderError as exc:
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
            monitor.active = True
            result["created"] += 1
    db.flush()
    return result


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
