"""Turn one search result into evidence: a signal type, and whether it supports the warning.

The backtest needs a classifier that anyone can read and rerun, so the default is keyword rules.
The word lists live in `keywords.py`.

Extension point for a model-based classifier
--------------------------------------------
Implement `EvidenceClassifier` and register it in `CLASSIFIERS`:

    class LlmClassifier:
        name = "llm"

        def classify(self, result, *, company, aliases=()):
            ...  # call the model with title + snippet only; return a Classification

    CLASSIFIERS["llm"] = LlmClassifier

then run with `--classifier llm`. Rules for one that calls a model:

- Give it only `result.title`, `result.snippet`, `result.source_name` and the company names.
  Do not let it fetch the page or search: the live page may have been edited after the step
  date, which would leak later knowledge into the backtest.
- Do not pass the case outcome, `told_date` or anything else from the case file.
- Models may know how a real case ended. Prompt for "what does this text say" and treat the
  result as an upper bound on what the product could have known.
- Cache answers by (url, title, snippet) so reruns are free and repeatable.

No model-calling classifier ships here on purpose.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from offerkavach.backtest import keywords as kw
from offerkavach.contracts.domain import SignalType
from offerkavach.contracts.ports import SearchResult


@dataclass(frozen=True)
class Classification:
    relevant: bool  # False: about another company; the result is dropped entirely
    signal_type: SignalType = SignalType.OTHER
    supports_risk: bool = False
    reason: str = ""


class EvidenceClassifier(Protocol):
    name: str

    def classify(
        self, result: SearchResult, *, company: str, aliases: Sequence[str] = ()
    ) -> Classification: ...


def _any(patterns: Sequence[str]) -> str:
    return "(?:" + "|".join(f"(?:{p})" for p in patterns) + ")"


def _compile(body: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){body}(?![\w-])")


_ALL_RISK = _any([p for _, patterns in kw.RISK_PATTERNS for p in patterns])
_RISK = tuple((signal, _compile(_any(patterns))) for signal, patterns in kw.RISK_PATTERNS)
_BROKEN_PROMISE = _compile(_any(kw.BROKEN_PROMISE_PATTERNS))
_NEGATED_RISK = _compile(rf"{_any(kw.NEGATORS)}\s+{kw.GAP}{_ALL_RISK}")
_DENIED_RISK = _compile(rf"{_ALL_RISK}\s+{kw.GAP}{_any(kw.TRAILING_DENIALS)}")
_NOT_A_DENIAL = _compile(_any(kw.NOT_A_DENIAL))
_REASSURANCE = _compile(_any(kw.REASSURANCE_PATTERNS))
_HIRING_ACTIVE = _compile(_any(kw.HIRING_ACTIVE_PATTERNS))
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+|\s+[|–—]\s+|\n+")
_MASK = " ~ "


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("’", "'")).strip().lower()


def strip_legal_suffixes(name: str) -> str:
    """ "Example Grocer Pvt Ltd" -> "Example Grocer". The press rarely prints the legal form."""
    n = " ".join(name.split()).strip(" ,.")
    changed = True
    while changed:
        changed = False
        for suffix in kw.LEGAL_SUFFIXES:
            if n.lower().endswith(" " + suffix):
                n = n[: -len(suffix)].strip(" ,.")
                changed = True
    return n


def search_names(names: Sequence[str]) -> list[str]:
    """Names as they should be searched and matched: suffixes removed, duplicates dropped."""
    out: list[str] = []
    for name in names:
        n = strip_legal_suffixes(name)
        if len(n) >= 2 and n.lower() not in (o.lower() for o in out):
            out.append(n)
    return out


def name_pattern(names: Sequence[str]) -> re.Pattern[str] | None:
    """Matches any of the names as whole words, with legal suffixes removed."""
    cleaned = sorted((normalise(n) for n in search_names(names)), key=len, reverse=True)
    if not cleaned:
        return None
    body = "|".join(re.escape(n).replace(r"\ ", r"\s+") for n in cleaned)
    return re.compile(rf"(?<![\w-])(?:{body})(?![\w-])")


class KeywordClassifier:
    """Transparent rules. Reads the title and snippet only.

    1. If no company name appears, the result is about something else and is dropped.
    2. Text is cut into segments: the title, then each sentence of the snippet. A segment counts
       if the title names the company, or the segment names it, or it directly follows a snippet
       sentence that names it ("The company also ..."). Other segments are ignored, so a layoff
       at a rival mentioned alongside our company is not pinned on it.
    3. In each counted segment, phrases that only look like denials ("no end to layoffs") are
       neutralised first. Then denied risks ("no layoffs", "denies hiring freeze", "layoff
       rumours") are removed. A broken promise ("will not honour offers") is a revoked offer.
       Then reassurances ("will honour all offers") are removed and noted.
    4. What is left is searched for risk words. The first signal type in `RISK_PATTERNS` with a
       match wins. So "cuts 500 jobs but will honour all offers" is still a layoffs signal.
    5. With no risk left: a reassurance or denial is a company statement against the warning;
       hiring news is `hiring_active`; anything else is `other`. None of these support risk.
    """

    name = "keyword"

    def classify(
        self, result: SearchResult, *, company: str, aliases: Sequence[str] = ()
    ) -> Classification:
        names = name_pattern((company, *aliases))
        title = normalise(result.title)
        sentences = [s for s in _SENTENCE_END.split(normalise(result.snippet)) if s]
        if names is None or not (names.search(title) or any(names.search(s) for s in sentences)):
            return Classification(relevant=False, reason="company not named in title or snippet")

        title_names = bool(names.search(title))
        counted = [title] if title_names else []
        previous_named = False
        for sentence in sentences:
            named = bool(names.search(sentence))
            if title_names or named or previous_named:
                counted.append(sentence)
            previous_named = named

        denied = reassured = hiring = False
        matched: dict[SignalType, str] = {}
        for segment in counted:
            segment = _NOT_A_DENIAL.sub(" amid ", segment)
            segment, n = _NEGATED_RISK.subn(_MASK, segment)
            segment, m = _DENIED_RISK.subn(_MASK, segment)
            denied = denied or bool(n or m)
            broken = _BROKEN_PROMISE.search(segment)
            if broken:
                matched.setdefault(SignalType.OFFER_REVOKED, broken.group(0))
                segment = _BROKEN_PROMISE.sub(_MASK, segment)
            segment, r = _REASSURANCE.subn(_MASK, segment)
            reassured = reassured or bool(r)
            hiring = hiring or bool(_HIRING_ACTIVE.search(segment))
            for signal, pattern in _RISK:
                found = pattern.search(segment)
                if found:
                    matched.setdefault(signal, found.group(0))

        for signal, _ in _RISK:
            if signal in matched:
                note = " (a reassurance or denial was also present)" if denied or reassured else ""
                return Classification(True, signal, True, f"matched '{matched[signal]}'{note}")
        if reassured or denied:
            what = "reassurance" if reassured else "denial of a risk"
            return Classification(True, SignalType.COMPANY_STATEMENT, False, f"{what}, no risk")
        if hiring:
            return Classification(True, SignalType.HIRING_ACTIVE, False, "hiring news, no risk")
        return Classification(True, SignalType.OTHER, False, "names the company, no risk words")


CLASSIFIERS: dict[str, Callable[[], EvidenceClassifier]] = {"keyword": KeywordClassifier}


def get_classifier(name: str) -> EvidenceClassifier:
    try:
        return CLASSIFIERS[name]()
    except KeyError:
        raise ValueError(f"unknown classifier {name!r}; known: {', '.join(CLASSIFIERS)}") from None
