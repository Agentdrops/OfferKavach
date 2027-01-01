"""In-memory `WebIntelProvider` for local runs, demos and tests. No network.

It ships with news and pages for a few invented companies so the whole flow can be shown
offline. Every site lives on the reserved `.example` domain. Dates are offsets from `now`, so a
fixed clock gives fixed output.

| Company | Picture |
| --- | --- |
| Zentrix Labs | layoffs and delayed onboarding on two sites, plus a company statement (risky) |
| Nimbus Kart | revoked offers and a hiring freeze (risky) |
| Veltora Systems | one report of pushed joining dates (unclear) |
| Harbourline Analytics | hiring and growing (calm) |
| Quillstone Software | campus batch joined on time (calm) |

A search returns a company's items only when the query names that company, so a company the
fake has never heard of gets no results instead of someone else's bad news.

Monitors come from `PollingMonitorMixin`. Ids and secrets are derived from the monitor spec, so
they survive a restart and `emit_change` can sign a delivery in any process.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit

from offerkavach.contracts.ports import MonitorSpec, ScrapedPage, SearchResult
from offerkavach.providers.common import in_date_window
from offerkavach.providers.polling import HEARTBEAT_TYPE, PollingMonitorMixin, SignedDelivery

_STOPWORDS = frozenset(
    "a an and are as at by for from in is of on or the to with india news latest".split()
)


@dataclass(frozen=True)
class _Item:
    """One searchable thing. `company` is None for general results anyone may match."""

    company: str | None
    title: str
    url: str
    snippet: str
    source_name: str
    days_ago: int | None  # None means the page carries no publish date
    news: bool = True


# (company, title, url, snippet, source, days ago)
_NEWS: tuple[tuple[str, str, str, str, str, int | None], ...] = (
    (
        "Zentrix Labs",
        "Zentrix Labs lays off 300 employees across Bengaluru and Pune",
        "https://dailyledger.example/business/zentrix-labs-layoffs",
        "Zentrix Labs has cut about 300 roles, close to 12% of its staff, in a restructuring "
        "the company linked to slower client spending.",
        "Daily Ledger",
        6,
    ),
    (
        "Zentrix Labs",
        "Zentrix Labs defers onboarding of campus hires to next quarter, students say",
        "https://campusbeat.example/placements/zentrix-labs-onboarding-deferred",
        "Graduates who accepted offers from Zentrix Labs say they received emails moving their "
        "joining date by at least three months, with no new date confirmed.",
        "Campus Beat",
        4,
    ),
    (
        "Zentrix Labs",
        "Statement on campus offers",
        "https://zentrixlabs.example/newsroom/statement-on-campus-offers",
        "Zentrix Labs says it intends to honour every campus offer and will share revised "
        "joining dates with colleges in the coming weeks.",
        "Zentrix Labs Newsroom",
        3,
    ),
    (
        "Zentrix Labs",
        "Zentrix Labs raises Series C to expand engineering teams",
        "https://startupsutra.example/funding/zentrix-labs-series-c",
        "The company said the round would fund new engineering centres and a larger campus "
        "hiring programme.",
        "Startup Sutra",
        400,
    ),
    (
        "Nimbus Kart",
        "Nimbus Kart revokes offers to 120 graduates, cites restructuring",
        "https://techpatrika.example/startups/nimbus-kart-revokes-offers",
        "Quick-commerce firm Nimbus Kart has withdrawn offers made to about 120 graduates "
        "during campus placements, according to letters seen by Tech Patrika.",
        "Tech Patrika",
        9,
    ),
    (
        "Nimbus Kart",
        "Nimbus Kart freezes hiring as funding round stalls",
        "https://startupsutra.example/news/nimbus-kart-hiring-freeze",
        "Nimbus Kart has paused all hiring until further notice after talks for a new funding "
        "round slowed, two people aware of the matter said.",
        "Startup Sutra",
        15,
    ),
    (
        "Nimbus Kart",
        "What is going on at Nimbus Kart? A thread from former interns",
        "https://campusforum.example/threads/nimbus-kart-interns",
        "Former interns discuss delayed stipends and cancelled conversions at Nimbus Kart.",
        "Campus Forum",
        None,
    ),
    (
        "Veltora Systems",
        "Veltora Systems pushes joining dates for some freshers by two months: report",
        "https://campusbeat.example/placements/veltora-systems-joining-dates",
        "Some graduates hired by Veltora Systems have been told their joining is moved by two "
        "months. The company has not commented.",
        "Campus Beat",
        12,
    ),
    (
        "Veltora Systems",
        "Veltora Systems wins five-year contract from a large private bank",
        "https://dailyledger.example/business/veltora-systems-bank-contract",
        "The deal is the largest in the history of Veltora Systems and will need several "
        "hundred engineers, the company said.",
        "Daily Ledger",
        20,
    ),
    (
        "Harbourline Analytics",
        "Harbourline Analytics to hire 500 engineers in Hyderabad this year",
        "https://dailyledger.example/business/harbourline-analytics-hiring",
        "Harbourline Analytics plans to add 500 engineers, including 200 campus hires, as it "
        "opens a second development centre.",
        "Daily Ledger",
        10,
    ),
    (
        "Harbourline Analytics",
        "Harbourline Analytics reports 22% revenue growth",
        "https://techpatrika.example/business/harbourline-analytics-results",
        "Revenue rose 22% year on year and the company raised its hiring target.",
        "Tech Patrika",
        30,
    ),
    (
        "Harbourline Analytics",
        "Harbourline Analytics opens new office in Chennai",
        "https://startupsutra.example/news/harbourline-analytics-chennai",
        "The Chennai office will seat 300 people and start with this year's graduate batch.",
        "Startup Sutra",
        45,
    ),
    (
        "Quillstone Software",
        "Quillstone Software welcomes its campus batch on schedule",
        "https://campusbeat.example/placements/quillstone-software-batch-joins",
        "All graduates hired by Quillstone Software joined on the planned date, the company "
        "and two colleges confirmed.",
        "Campus Beat",
        14,
    ),
    (
        "Quillstone Software",
        "Quillstone Software named among the best workplaces for new graduates",
        "https://dailyledger.example/careers/quillstone-software-best-workplaces",
        "The survey cited on-time onboarding and a structured training programme.",
        "Daily Ledger",
        60,
    ),
    (
        "Quillstone Software",
        "Quillstone Software closes funding round led by existing investors",
        "https://techpatrika.example/funding/quillstone-software-round",
        "The company said the money would go to product development and hiring.",
        "Tech Patrika",
        80,
    ),
)

# (company or None, title, url, snippet, source, page markdown)
_WEB: tuple[tuple[str | None, str, str, str, str, str], ...] = (
    (
        "Zentrix Labs",
        "Careers at Zentrix Labs",
        "https://zentrixlabs.example/careers",
        "There are no open positions at this time.",
        "zentrixlabs.example",
        "# Careers at Zentrix Labs\n\nThere are no open positions at this time. "
        "Applications for the graduate programme are paused.\n",
    ),
    (
        "Nimbus Kart",
        "Jobs at Nimbus Kart",
        "https://nimbuskart.example/careers",
        "We are not hiring right now.",
        "nimbuskart.example",
        "# Jobs at Nimbus Kart\n\nWe are not hiring right now. Please check back later.\n",
    ),
    (
        "Veltora Systems",
        "Veltora Systems careers",
        "https://veltorasystems.example/careers",
        "14 open roles in engineering and delivery.",
        "veltorasystems.example",
        "# Veltora Systems careers\n\n14 open roles.\n\n- Software Engineer, Pune\n"
        "- QA Engineer, Pune\n- Delivery Analyst, Mumbai\n",
    ),
    (
        "Harbourline Analytics",
        "Careers at Harbourline Analytics",
        "https://harbourline.example/careers",
        "86 open roles, including Graduate Engineer Trainee.",
        "harbourline.example",
        "# Careers at Harbourline Analytics\n\n86 open roles.\n\n"
        "- Graduate Engineer Trainee, Hyderabad\n- Data Engineer, Hyderabad\n"
        "- Analyst, Chennai\n",
    ),
    (
        "Quillstone Software",
        "Work at Quillstone Software",
        "https://quillstone.example/careers",
        "31 open roles. Campus programme applications open.",
        "quillstone.example",
        "# Work at Quillstone Software\n\n31 open roles.\n\n"
        "- Associate Software Engineer, Bengaluru\n- Support Engineer, Kochi\n",
    ),
    (
        None,
        "Orchardbyte Technologies graduate engineer trainee programme: applications open",
        "https://orchardbyte.example/careers/graduate-programme",
        "Orchardbyte Technologies is hiring freshers as graduate engineer trainees in Pune "
        "and Coimbatore.",
        "orchardbyte.example",
        "# Graduate engineer trainee programme\n\nOrchardbyte Technologies is hiring freshers "
        "for software engineer trainee roles in Pune and Coimbatore. Colleges can write to "
        "the campus team to schedule a drive.\n",
    ),
    (
        None,
        "Kestrel Grid is hiring software engineer freshers in Pune",
        "https://kestrelgrid.example/jobs/software-engineer-freshers",
        "Kestrel Grid has 40 openings for fresh graduates in software engineering and is "
        "open to off-campus and campus drives.",
        "kestrelgrid.example",
        "# Software engineer (freshers)\n\nKestrel Grid has 40 openings for fresh graduates. "
        "Campus drives can be arranged for batches of 20 or more students.\n",
    ),
    (
        None,
        "Companies hiring freshers this season: a running list",
        "https://jobsgazette.example/lists/companies-hiring-freshers",
        "A list of companies recruiting graduate engineers and freshers, updated weekly.",
        "Jobs Gazette",
        "# Companies hiring freshers this season\n\n- Orchardbyte Technologies: graduate "
        "engineer trainees\n- Kestrel Grid: software engineers\n- Harbourline Analytics: "
        "graduate engineer trainees\n",
    ),
)

FIXTURE_COMPANIES: tuple[str, ...] = tuple(dict.fromkeys(row[0] for row in _NEWS))


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.casefold())) - _STOPWORDS


def _names_company(query: str, company: str) -> bool:
    """True when the query names the company in full or by its distinctive first word."""
    folded = query.casefold()
    if company.casefold() in folded:
        return True
    first = company.casefold().split()[0]
    return len(first) >= 5 and first in _tokens(query)


class FakeProvider(PollingMonitorMixin):
    name = "fake"

    def __init__(
        self,
        *,
        now: Callable[[], datetime] | None = None,
        with_fixtures: bool = True,
    ) -> None:
        self._clock = now or (lambda: datetime.now(UTC))
        self.monitor_store = {}
        self._items: list[_Item] = []
        self._fixed_dates: dict[str, datetime | None] = {}
        self._pages: dict[str, tuple[str, str]] = {}
        if with_fixtures:
            self._load_fixtures()

    def _load_fixtures(self) -> None:
        for company, title, url, snippet, source, days_ago in _NEWS:
            self._items.append(_Item(company, title, url, snippet, source, days_ago))
            self._pages[url] = (title, f"# {title}\n\n*{source}*\n\n{snippet}\n")
        for company, title, url, snippet, source, markdown in _WEB:
            self._items.append(_Item(company, title, url, snippet, source, None, news=False))
            self._pages[url] = (title, markdown)

    # ---------- helpers for tests and demos ----------

    def add_news(
        self,
        company: str | None,
        title: str,
        url: str,
        *,
        snippet: str = "",
        source_name: str = "",
        published_at: datetime | None = None,
        markdown: str | None = None,
    ) -> SearchResult:
        """Add a news result. `company=None` makes it match on words alone."""
        self._items.append(_Item(company, title, url, snippet, source_name, None))
        self._fixed_dates[url] = published_at
        self._pages[url] = (title, markdown or f"# {title}\n\n{snippet}\n")
        return SearchResult(title, url, snippet, source_name, published_at)

    def add_web_result(
        self,
        company: str | None,
        title: str,
        url: str,
        *,
        snippet: str = "",
        source_name: str = "",
        markdown: str | None = None,
    ) -> SearchResult:
        self._items.append(_Item(company, title, url, snippet, source_name, None, news=False))
        self._pages[url] = (title, markdown or f"# {title}\n\n{snippet}\n")
        return SearchResult(title, url, snippet, source_name, None)

    def add_page(self, url: str, title: str, markdown: str) -> None:
        """Set or replace what `scrape(url)` returns."""
        self._pages[url] = (title, markdown)

    @property
    def monitors(self) -> dict[str, MonitorSpec]:
        return {key: monitor.spec for key, monitor in self.monitor_store.items()}

    @staticmethod
    def secret_for(external_id: str) -> str:
        digest = hashlib.sha256(f"fake-secret:{external_id}".encode()).hexdigest()
        return f"fake-whsec-{digest[:32]}"

    def emit_change(
        self,
        monitor_external_id: str,
        summary: str = "Something changed",
        *,
        url: str | None = None,
        event_id: str | None = None,
        secret: str | None = None,
    ) -> SignedDelivery:
        """A signed change webhook for a monitor, ready to POST to `/api/v1/webhooks/fake`."""
        return self.build_delivery(
            monitor_external_id,
            secret or self.secret_for(monitor_external_id),
            summary=summary,
            url=url,
            event_id=event_id,
        )

    def emit_heartbeat(self, monitor_external_id: str, *, secret: str | None = None):
        """A signed delivery that is not a change; the webhook route must ignore it."""
        return self.build_delivery(
            monitor_external_id,
            secret or self.secret_for(monitor_external_id),
            summary="run completed",
            event_type=HEARTBEAT_TYPE,
        )

    # ---------- monitors ----------

    def _new_monitor_identity(self, spec: MonitorSpec) -> tuple[str, str]:
        key = "\n".join([spec.kind, spec.target, spec.name, spec.webhook_url or ""])
        external_id = f"fake-mon-{hashlib.sha256(key.encode()).hexdigest()[:16]}"
        return external_id, self.secret_for(external_id)

    # ---------- search and scrape ----------

    def _published(self, item: _Item) -> datetime | None:
        if item.url in self._fixed_dates:
            return self._fixed_dates[item.url]
        if item.days_ago is None:
            return None
        return self._clock() - timedelta(days=item.days_ago)

    def _search(self, query: str, *, news_only: bool) -> list[SearchResult]:
        query_tokens = _tokens(query)
        ranked: list[tuple[int, float, int, SearchResult]] = []
        for index, item in enumerate(self._items):
            if news_only and not item.news:
                continue
            overlap = len(query_tokens & _tokens(f"{item.title} {item.snippet}"))
            if item.company is not None:
                if not _names_company(query, item.company):
                    continue
            elif overlap < max(1, (len(query_tokens) + 1) // 2):
                continue
            published = self._published(item)
            source = item.source_name or (urlsplit(item.url).hostname or "")
            result = SearchResult(item.title, item.url, item.snippet, source, published)
            stamp = published.timestamp() if published else float("-inf")
            ranked.append((0 if news_only else -overlap, -stamp, index, result))
        ranked.sort(key=lambda row: row[:3])
        return [row[3] for row in ranked]

    def search_news(
        self,
        query: str,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        matches = [
            result
            for result in self._search(query, news_only=True)
            if in_date_window(result.published_at, since, until)
        ]
        return matches[: max(0, limit)]

    def search_web(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        return self._search(query, news_only=False)[: max(0, limit)]

    def scrape(self, url: str) -> ScrapedPage:
        title, markdown = self._pages.get(
            url,
            (url, f"# {url}\n\nThe fake provider has no saved content for this address.\n"),
        )
        return ScrapedPage(url=url, title=title, markdown=markdown, fetched_at=self._clock())
