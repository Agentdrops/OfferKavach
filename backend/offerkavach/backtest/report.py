"""Aggregate numbers, the go / no-go line, and the three output files."""

from __future__ import annotations

import csv
import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from offerkavach.backtest.replay import CaseResult, StepStatus

SMALL_SAMPLE_NOTE = (
    "Small samples make these rates rough. With a handful of cases, one case moving changes a "
    "rate by many points; read the 95% ranges, not just the percentages."
)
WarningLevel = Literal["amber", "red"]


@dataclass(frozen=True)
class Thresholds:
    min_warned_share: float = 0.60  # go needs at least this share of bad cases warned in time
    warning_weeks: int = 8  # "in time" means this many weeks before students were told
    max_red_false_alarm_rate: float = 1 / 3  # go needs the red false-alarm rate below this
    warning_level: WarningLevel = "amber"  # which first warning counts: amber-or-red, or red

    def __post_init__(self) -> None:
        if not 0 <= self.min_warned_share <= 1 or not 0 <= self.max_red_false_alarm_rate <= 1:
            raise ValueError("shares and rates must be between 0 and 1")
        if self.warning_weeks < 0:
            raise ValueError("warning_weeks must not be negative")


@dataclass(frozen=True)
class Rate:
    hits: int
    total: int

    @property
    def share(self) -> float | None:
        return self.hits / self.total if self.total else None

    @property
    def interval(self) -> tuple[float, float] | None:
        """Wilson 95% interval: the plausible range for the true rate given so few cases."""
        if not self.total:
            return None
        z = 1.96
        n, p = self.total, self.hits / self.total
        centre = (p + z * z / (2 * n)) / (1 + z * z / n)
        half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
        return max(0.0, centre - half), min(1.0, centre + half)

    def __str__(self) -> str:
        if not self.total:
            return "no cases"
        low, high = self.interval  # type: ignore[misc]
        return f"{self.hits} of {self.total} ({self.share:.0%}; 95% range {low:.0%} to {high:.0%})"


@dataclass(frozen=True)
class LevelStats:
    """Bad-case numbers for one definition of "warning"."""

    warned_8_weeks: Rate
    warned_4_weeks: Rate
    warned_at_all: Rate
    warned_before_hiring_close: Rate
    warned_in_time: Rate  # at the configured `warning_weeks`
    median_lead_days: float | None
    lead_days: tuple[int, ...]


@dataclass(frozen=True)
class Summary:
    thresholds: Thresholds
    bad: int
    honoured: int
    failed: int
    amber_or_red: LevelStats
    red: LevelStats
    false_alarm_any: Rate
    false_alarm_amber: Rate
    false_alarm_red: Rate
    verdict: Literal["GO", "NO-GO", "CANNOT DECIDE"]
    verdict_line: str
    notes: tuple[str, ...] = field(default=())


def _first(result: CaseResult, level: WarningLevel) -> StepStatus | None:
    return result.first_prepare_backup if level == "red" else result.first_warning


def _level_stats(bad: Sequence[CaseResult], level: WarningLevel, weeks: int) -> LevelStats:
    firsts = [(_first(r, level), r) for r in bad]
    leads = [r.lead_days(step) for step, r in firsts]
    known = tuple(d for d in leads if d is not None)

    def at_least(days: int) -> Rate:
        return Rate(sum(1 for d in known if d >= days), len(bad))

    return LevelStats(
        warned_8_weeks=at_least(56),
        warned_4_weeks=at_least(28),
        warned_at_all=Rate(len(known), len(bad)),
        warned_before_hiring_close=Rate(
            sum(1 for step, r in firsts if r.before_hiring_close(step)), len(bad)
        ),
        warned_in_time=at_least(weeks * 7),
        median_lead_days=statistics.median(known) if known else None,
        lead_days=known,
    )


def summarise(results: Sequence[CaseResult], thresholds: Thresholds | None = None) -> Summary:
    thresholds = thresholds or Thresholds()
    ok = [r for r in results if r.error is None]
    bad = [r for r in ok if r.case.is_bad]
    honoured = [r for r in ok if not r.case.is_bad]

    amber_or_red = _level_stats(bad, "amber", thresholds.warning_weeks)
    red = _level_stats(bad, "red", thresholds.warning_weeks)
    false_any = Rate(sum(1 for r in honoured if r.first_warning), len(honoured))
    false_amber = Rate(sum(1 for r in honoured if r.first_ask_hr), len(honoured))
    false_red = Rate(sum(1 for r in honoured if r.first_prepare_backup), len(honoured))

    chosen = red if thresholds.warning_level == "red" else amber_or_red
    in_time = chosen.warned_in_time
    kind = "red" if thresholds.warning_level == "red" else "amber or red"
    notes: list[str] = []
    if thresholds.warning_level == "amber":
        notes.append(
            "The warning share counts amber or red, while the false-alarm test counts red only. "
            "Compare like with like using the tables below before relying on the verdict."
        )
    if len(ok) < len(results):
        notes.append(f"{len(results) - len(ok)} case(s) failed and are left out of every rate.")

    if not bad or not honoured:
        missing = "bad (delayed or cancelled)" if not bad else "honoured"
        verdict: Literal["GO", "NO-GO", "CANNOT DECIDE"] = "CANNOT DECIDE"
        line = f"CANNOT DECIDE: the case list has no usable {missing} cases."
    else:
        recall_ok = in_time.share >= thresholds.min_warned_share  # type: ignore[operator]
        alarms_ok = false_red.share < thresholds.max_red_false_alarm_rate  # type: ignore[operator]
        verdict = "GO" if recall_ok and alarms_ok else "NO-GO"
        line = (
            f"{verdict}: {in_time.hits} of {in_time.total} bad cases ({in_time.share:.0%}) had "
            f"{kind} at least {thresholds.warning_weeks} weeks before students were told "
            f"(need at least {thresholds.min_warned_share:.0%}: "
            f"{'met' if recall_ok else 'not met'}); "
            f"{false_red.hits} of {false_red.total} honoured cases ({false_red.share:.0%}) were "
            f"flagged red (need fewer than {thresholds.max_red_false_alarm_rate:.0%}: "
            f"{'met' if alarms_ok else 'not met'})."
        )

    return Summary(
        thresholds=thresholds,
        bad=len(bad),
        honoured=len(honoured),
        failed=len(results) - len(ok),
        amber_or_red=amber_or_red,
        red=red,
        false_alarm_any=false_any,
        false_alarm_amber=false_amber,
        false_alarm_red=false_red,
        verdict=verdict,
        verdict_line=line,
        notes=tuple(notes),
    )


# ---------- files ----------

CASE_COLUMNS = (
    "company",
    "outcome",
    "offer_date",
    "told_date",
    "hiring_close_date",
    "walk_end",
    "steps",
    "searches",
    "evidence_items",
    "risk_items",
    "first_ask_hr_date",
    "first_prepare_backup_date",
    "first_warning_date",
    "first_warning_status",
    "first_warning_reason",
    "first_warning_urls",
    "lead_days_first_warning",
    "lead_days_prepare_backup",
    "first_warning_before_hiring_close",
    "prepare_backup_before_hiring_close",
    "final_status",
    "dropped_later_than_step",
    "dropped_undated",
    "dropped_other_company",
    "error",
)

EVIDENCE_COLUMNS = (
    "company",
    "outcome",
    "evidence_id",
    "url",
    "source_name",
    "title",
    "snippet",
    "published_at",
    "first_seen_step",
    "query",
    "signal_type",
    "supports_risk",
    "classifier_reason",
    "in_first_warning",
    "in_first_prepare_backup",
)


def _d(value: object) -> str:
    return "" if value is None else str(value)


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"


def case_row(r: CaseResult) -> dict[str, str]:
    warning = r.first_warning
    red = r.first_prepare_backup
    amber = r.first_ask_hr
    return {
        "company": r.case.company,
        "outcome": r.case.outcome.value,
        "offer_date": r.case.offer_date.isoformat(),
        "told_date": _d(r.case.told_date),
        "hiring_close_date": r.case.hiring_close_date.isoformat(),
        "walk_end": r.walk_end.isoformat(),
        "steps": str(len(r.timeline)),
        "searches": str(r.searches),
        "evidence_items": str(len(r.evidence)),
        "risk_items": str(sum(1 for e in r.evidence if e.supports_risk)),
        "first_ask_hr_date": _d(amber.step if amber else None),
        "first_prepare_backup_date": _d(red.step if red else None),
        "first_warning_date": _d(warning.step if warning else None),
        "first_warning_status": warning.status.value if warning else "",
        "first_warning_reason": warning.reason if warning else "",
        "first_warning_urls": " ".join(e.url for e in r.evidence_for(warning)),
        "lead_days_first_warning": _d(r.lead_days(warning)),
        "lead_days_prepare_backup": _d(r.lead_days(red)),
        "first_warning_before_hiring_close": _yes_no(r.before_hiring_close(warning)),
        "prepare_backup_before_hiring_close": _yes_no(r.before_hiring_close(red)),
        "final_status": r.final_status.value if r.final_status else "",
        "dropped_later_than_step": str(r.dropped_later),
        "dropped_undated": str(r.dropped_undated),
        "dropped_other_company": str(r.dropped_other_company),
        "error": r.error or "",
    }


def evidence_rows(r: CaseResult) -> list[dict[str, str]]:
    in_warning = set(r.first_warning.evidence_ids) if r.first_warning else set()
    in_red = set(r.first_prepare_backup.evidence_ids) if r.first_prepare_backup else set()
    return [
        {
            "company": r.case.company,
            "outcome": r.case.outcome.value,
            "evidence_id": e.id,
            "url": e.url,
            "source_name": e.source_name,
            "title": e.title,
            "snippet": e.snippet,
            "published_at": e.published_at.isoformat(),
            "first_seen_step": e.first_seen_step.isoformat(),
            "query": e.query,
            "signal_type": e.signal_type.value,
            "supports_risk": _yes_no(e.supports_risk),
            "classifier_reason": e.classifier_reason,
            "in_first_warning": _yes_no(e.id in in_warning),
            "in_first_prepare_backup": _yes_no(e.id in in_red),
        }
        for e in sorted(r.evidence, key=lambda e: (e.published_at.isoformat(), e.url))
    ]


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns))
        writer.writeheader()
        writer.writerows(rows)


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _days(value: float | None) -> str:
    if value is None:
        return "no warnings"
    return f"{value:g} days ({value / 7:.1f} weeks)"


def _warning_line(r: CaseResult, label: str, step: StepStatus | None) -> str:
    if step is None:
        return f"- {label}: never"
    parts = [f"- {label}: {step.step.isoformat()}"]
    lead = r.lead_days(step)
    if lead is not None:
        unit = "day" if lead == 1 else "days"
        parts.append(f"{lead} {unit} ({lead / 7:.1f} weeks) before students were told")
    when = "before" if r.before_hiring_close(step) else "NOT before"
    parts.append(f"{when} hiring closed")
    return ", ".join(parts)


def render_markdown(
    results: Sequence[CaseResult], summary: Summary, run_info: dict[str, str]
) -> str:
    t = summary.thresholds
    out: list[str] = ["# Backtest report", ""]
    out += [f"- {key}: {value}" for key, value in run_info.items()]
    out += [
        f"- Cases: {summary.bad} bad (delayed or cancelled), {summary.honoured} honoured"
        + (f", {summary.failed} failed" if summary.failed else ""),
        "",
        "## Verdict",
        "",
        f"**{summary.verdict_line}**",
        "",
        SMALL_SAMPLE_NOTE,
        "",
    ]
    out += [f"Note: {note}" for note in summary.notes]
    if summary.notes:
        out.append("")

    a, r = summary.amber_or_red, summary.red
    out += [
        "## Bad cases: was there a warning in time?",
        "",
        "A warning date is the step date on which the officer would first have seen the status, "
        "not the date of the article behind it.",
        "",
        "| Measure | Amber or red | Red only |",
        "| --- | --- | --- |",
        f"| Warned 8+ weeks before students were told | {a.warned_8_weeks} | {r.warned_8_weeks} |",
        f"| Warned 4+ weeks before students were told | {a.warned_4_weeks} | {r.warned_4_weeks} |",
    ]
    if t.warning_weeks not in (4, 8):
        out.append(
            f"| Warned {t.warning_weeks}+ weeks before students were told "
            f"| {a.warned_in_time} | {r.warned_in_time} |"
        )
    out += [
        f"| Warned before hiring closed | {a.warned_before_hiring_close} "
        f"| {r.warned_before_hiring_close} |",
        f"| Warned at all before students were told | {a.warned_at_all} | {r.warned_at_all} |",
        f"| Median lead time, warned cases only | {_days(a.median_lead_days)} "
        f"| {_days(r.median_lead_days)} |",
        "",
        '"Before hiring closed" is the number that matters most: after that date students have '
        "few backup options left.",
        "",
        "## Honoured cases: false alarms",
        "",
        "| Measure | Honoured cases |",
        "| --- | --- |",
        f"| Showed amber (ask HR) at some point | {summary.false_alarm_amber} |",
        f"| Showed red (prepare backup) at some point | {summary.false_alarm_red} |",
        f"| Showed amber or red at some point | {summary.false_alarm_any} |",
        "",
        "## Data checks",
        "",
    ]
    later = sum(x.dropped_later for x in results)
    undated = sum(x.dropped_undated for x in results)
    other = sum(x.dropped_other_company for x in results)
    out += [
        f"- Results refused because they were published after the step date: {later}"
        + (
            " (the provider is not honouring `until`; they were excluded, but treat its date "
            "filtering with suspicion)"
            if later
            else ""
        ),
        f"- Results refused because they had no publish date: {undated}",
        f"- Results dropped because they did not name the company: {other}",
    ]
    silent = [x.case.company for x in results if x.error is None and not x.evidence]
    if silent:
        out.append(
            "- Cases where search returned nothing usable at all (likely a search-recall "
            f"problem, not proof of silence): {', '.join(silent)}"
        )
    failed = [x for x in results if x.error]
    out += [f"- FAILED {x.case.company}: {x.error}" for x in failed]
    out += ["", "## Cases", ""]

    for x in results:
        c = x.case
        told = f", students told {c.told_date.isoformat()}" if c.told_date else ""
        out += [
            f"### {c.company} ({c.outcome.value})",
            "",
            f"- Offers made {c.offer_date.isoformat()}{told}, hiring closed "
            f"{c.hiring_close_date.isoformat()}; replayed to {x.walk_end.isoformat()} in "
            f"{len(x.timeline)} steps",
        ]
        if x.error:
            out += [f"- FAILED: {x.error}", ""]
            continue
        out += [
            _warning_line(x, "First amber (ask HR)", x.first_ask_hr),
            _warning_line(x, "First red (prepare backup)", x.first_prepare_backup),
            f"- Status at the end of the replay: {x.final_status.value if x.final_status else ''}",
        ]
        if not c.is_bad and x.first_warning:
            out.append("- This is a false alarm: the company honoured its offers.")
        for label, step in (
            ("first amber", x.first_ask_hr),
            ("first red", x.first_prepare_backup),
        ):
            if step is None:
                continue
            out += ["", f"Evidence behind the {label} ({step.reason}):", ""]
            out += [
                f"- {e.published_at.date().isoformat()} `{e.signal_type.value}` "
                f"{_cell(e.title)} ({_cell(e.source_name) or 'source unknown'}) <{e.url}>"
                for e in x.evidence_for(step)
            ]
        out.append("")

    out += [
        "## Limits",
        "",
        "News search misses old articles, remembered cases are not a fair sample, and the "
        "keyword classifier has blind spots. See `docs/backtest.md` before acting on this.",
        "",
    ]
    return "\n".join(out)


def write_reports(
    out_dir: str | Path,
    results: Sequence[CaseResult],
    summary: Summary,
    run_info: dict[str, str],
) -> dict[str, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "report": out_dir / "report.md",
        "cases": out_dir / "cases.csv",
        "evidence": out_dir / "evidence.csv",
    }
    paths["report"].write_text(render_markdown(results, summary, run_info), encoding="utf-8")
    _write_csv(paths["cases"], CASE_COLUMNS, [case_row(r) for r in results])
    _write_csv(
        paths["evidence"], EVIDENCE_COLUMNS, [row for r in results for row in evidence_rows(r)]
    )
    return paths
