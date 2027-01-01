"""Command line: `python -m offerkavach.backtest run --cases cases.csv --out report_dir`."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from offerkavach.backtest.cache import CachedNews, NewsSearcher
from offerkavach.backtest.cases import load_cases
from offerkavach.backtest.classifier import CLASSIFIERS, get_classifier
from offerkavach.backtest.replay import ReplayConfig, plan_searches, replay_case
from offerkavach.backtest.report import SMALL_SAMPLE_NOTE, Thresholds, summarise, write_reports
from offerkavach.contracts.ports import ProviderError

# No money is spent, so no --yes is needed. Nothing is cached either: there is nothing to save,
# and the fake provider dates its news relative to today, so a stored answer would go stale.
FREE_PROVIDERS = ("fake",)
DEFAULT_CACHE_DIR = ".data/backtest-cache"  # .data/ is git-ignored


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m offerkavach.backtest",
        description="Replay past campus-offer cases using only news published before each date.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("validate", help="check a case list and stop")
    check.add_argument("--cases", required=True, help="CSV of cases (see cases.example.csv)")

    run = sub.add_parser("run", help="replay the cases and write the report")
    run.add_argument("--cases", required=True, help="CSV of cases (see cases.example.csv)")
    run.add_argument(
        "--out", required=True, help="directory for report.md, cases.csv and evidence.csv"
    )
    run.add_argument("--provider", choices=("fake", "contextdev"), default="fake")
    run.add_argument("--yes", action="store_true", help="confirm paid provider calls")
    run.add_argument("--dry-run", action="store_true", help="print the call estimate and stop")
    run.add_argument("--step-days", type=int, default=7, help="days between steps (default 7)")
    run.add_argument(
        "--honoured-grace-days",
        type=int,
        default=60,
        help="honoured cases are replayed this many days past hiring_close_date (default 60)",
    )
    run.add_argument("--window-days", type=int, default=90, help="rules window (default 90)")
    run.add_argument("--min-coverage", type=int, default=3, help="rules min coverage (default 3)")
    run.add_argument("--limit", type=int, default=10, help="results per search (default 10)")
    run.add_argument("--classifier", choices=sorted(CLASSIFIERS), default="keyword")
    run.add_argument("--cache-dir", default=DEFAULT_CACHE_DIR, help="search cache directory")
    run.add_argument(
        "--no-cache",
        action="store_true",
        help="bypass the cache: neither read nor write it (the fake provider is never cached)",
    )
    run.add_argument(
        "--skip-invalid", action="store_true", help="run the valid rows even if some rows fail"
    )
    run.add_argument(
        "--min-warned-share",
        type=float,
        default=0.60,
        help="go needs at least this share of bad cases warned in time (default 0.60)",
    )
    run.add_argument(
        "--warning-weeks",
        type=int,
        default=8,
        help="'in time' means this many weeks before students were told (default 8)",
    )
    run.add_argument(
        "--max-red-false-alarm-rate",
        type=float,
        default=1 / 3,
        help="go needs the share of honoured cases flagged red below this (default 0.333)",
    )
    run.add_argument(
        "--warning-level",
        choices=("amber", "red"),
        default="amber",
        help="which first warning counts for the go line: amber-or-red, or red only",
    )
    return parser


def load_provider(name: str) -> NewsSearcher:
    """Build the provider through the app factory, the same way the product does."""
    os.environ["WEB_PROVIDER"] = name
    from offerkavach.config import get_settings
    from offerkavach.providers.factory import get_provider

    get_settings.cache_clear()
    get_provider.cache_clear()
    return get_provider()


def main(argv: Sequence[str] | None = None, *, provider: NewsSearcher | None = None) -> int:
    """Returns the exit code. `provider` lets tests pass their own and skip the factory."""
    args = build_parser().parse_args(argv)
    cases, errors = load_cases(args.cases)
    for error in errors:
        print(f"{args.cases}: {error}", file=sys.stderr)

    if args.command == "validate":
        print(f"{len(cases)} valid case(s), {len(errors)} problem(s)")
        return 1 if errors else 0

    if errors and not (args.skip_invalid and cases):
        print("Fix the case list, or pass --skip-invalid to run the valid rows.", file=sys.stderr)
        return 2

    try:
        config = ReplayConfig(
            step_days=args.step_days,
            honoured_grace_days=args.honoured_grace_days,
            window_days=args.window_days,
            min_coverage=args.min_coverage,
            limit=args.limit,
        )
        thresholds = Thresholds(
            min_warned_share=args.min_warned_share,
            warning_weeks=args.warning_weeks,
            max_red_false_alarm_rate=args.max_red_false_alarm_rate,
            warning_level=args.warning_level,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    # Estimate before anything is spent. Checking the cache needs no provider and no key.
    use_cache = not args.no_cache and args.provider not in FREE_PROVIDERS
    probe = CachedNews(
        _NoProvider(), args.cache_dir, provider_name=args.provider, enabled=use_cache
    )
    planned = [s for case in cases for s in plan_searches(case, config)]
    cached = sum(
        probe.is_cached(s.query, since=s.since, until=s.until, limit=config.limit) for s in planned
    )
    print(
        f"{len(cases)} case(s), {len(planned)} searches planned: {cached} already cached, "
        f"up to {len(planned) - cached} call(s) to the '{args.provider}' provider. "
        "A provider may make more than one billable request per call when it pages."
    )
    if args.dry_run:
        return 0
    if args.provider not in FREE_PROVIDERS and not args.yes:
        print(
            f"'{args.provider}' calls cost money. Re-run with --yes to go ahead, "
            "or raise --step-days to make fewer calls.",
            file=sys.stderr,
        )
        return 2

    if provider is None:
        try:
            provider = load_provider(args.provider)
        except (NotImplementedError, ImportError, ProviderError) as exc:
            # ProviderError: the adapter refused to start, for example with no API key set
            print(f"error: cannot build provider '{args.provider}': {exc}", file=sys.stderr)
            return 2
    news = CachedNews(provider, args.cache_dir, provider_name=args.provider, enabled=use_cache)
    classifier = get_classifier(args.classifier)

    results = []
    for number, case in enumerate(cases, start=1):
        result = replay_case(case, news, classifier, config)
        state = f"FAILED: {result.error}" if result.error else "done"
        print(f"[{number}/{len(cases)}] {case.company}: {state}")
        results.append(result)

    summary = summarise(results, thresholds)
    run_info = {
        "Generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "Case list": str(Path(args.cases)),
        "Provider": args.provider,
        "Classifier": args.classifier,
        "Step": f"{config.step_days} day(s); rules window {config.window_days} days, "
        f"min coverage {config.min_coverage}; honoured cases watched "
        f"{config.honoured_grace_days} days past hiring close",
        "Searches": f"{news.calls} provider call(s), {news.hits} served from cache",
    }
    paths = write_reports(args.out, results, summary, run_info)

    print()
    print(summary.verdict_line)
    print(SMALL_SAMPLE_NOTE)
    for note in summary.notes:
        print(f"Note: {note}")
    print(f"Provider calls made: {news.calls}; served from cache: {news.hits}")
    for path in paths.values():
        print(f"Wrote {path}")
    return 1 if any(r.error for r in results) else 0


class _NoProvider:
    def search_news(self, query, *, since=None, until=None, limit=10):  # pragma: no cover
        raise RuntimeError("the estimate must not call a provider")
