"""Status rules. Pure and deterministic: the AI never picks the colour.

Frozen contract: see "Status rules" in the design spec.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import tldextract

from offerkavach.contracts.domain import STRONG_SIGNALS, SignalType, Status

# Bundled suffix list only: no network and no cache directory to write.
_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)


@dataclass(frozen=True)
class RuleEvidence:
    id: str
    signal_type: SignalType
    url: str
    supports_risk: bool
    captured_at: datetime


@dataclass(frozen=True)
class RuleOutcome:
    status: Status
    reason: str
    evidence_ids: tuple[str, ...]


def source_key(url: str) -> str:
    """Registrable domain of a URL; two URLs with the same key are one source."""
    host = urlparse(url).hostname or url
    parts = _extract(host)
    return (parts.top_domain_under_public_suffix or host).lower()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def evaluate(
    evidence: Iterable[RuleEvidence],
    *,
    now: datetime,
    window_days: int = 90,
    min_coverage: int = 3,
) -> RuleOutcome:
    cutoff = _aware(now) - timedelta(days=window_days)
    recent = [e for e in evidence if _aware(e.captured_at) >= cutoff]
    risk = [e for e in recent if e.supports_risk]
    ids = tuple(sorted(e.id for e in risk))

    if risk:
        sources = {source_key(e.url) for e in risk}
        strong = [e for e in risk if e.signal_type in STRONG_SIGNALS]
        if len(sources) >= 2 and strong:
            return RuleOutcome(
                Status.PREPARE_BACKUP,
                f"{len(sources)} independent sources, {len(strong)} strong signal(s)",
                ids,
            )
        why = "one source only" if len(sources) < 2 else "no strong signal"
        return RuleOutcome(Status.ASK_HR, f"{len(risk)} risk item(s), {why}", ids)

    if len(recent) < min_coverage:
        return RuleOutcome(
            Status.NOT_ENOUGH_INFO,
            f"{len(recent)} item(s) in the last {window_days} days, need {min_coverage}",
            (),
        )
    return RuleOutcome(
        Status.NO_WARNING_SIGNS,
        f"no risk evidence in {len(recent)} item(s) from the last {window_days} days",
        (),
    )
