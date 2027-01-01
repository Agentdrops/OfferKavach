import pytest
from conftest import article

from offerkavach.backtest.classifier import CLASSIFIERS, KeywordClassifier, get_classifier
from offerkavach.contracts.domain import SignalType

C = KeywordClassifier()
CO = "Example Grocer Pvt Ltd"


def classify(title, snippet="", aliases=()):
    return C.classify(
        article("2025-01-01", title, "https://n.example/a", snippet), company=CO, aliases=aliases
    )


@pytest.mark.parametrize(
    ("title", "signal"),
    [
        ("Example Grocer lays off 300 employees", SignalType.LAYOFFS),
        ("Example Grocer to cut 10% of its workforce", SignalType.LAYOFFS),
        ("Job cuts at Example Grocer as funding dries up", SignalType.LAYOFFS),
        ("Example Grocer revokes 67 campus job offers", SignalType.OFFER_REVOKED),
        ("Campus offers rescinded by Example Grocer", SignalType.OFFER_REVOKED),
        ("Example Grocer delays onboarding of freshers", SignalType.ONBOARDING_DELAY),
        ("Joining dates deferred at Example Grocer", SignalType.ONBOARDING_DELAY),
        ("Example Grocer pushes joining dates by two months", SignalType.ONBOARDING_DELAY),
        ("Example Grocer freezes hiring for the year", SignalType.HIRING_FREEZE),
        ("Example Grocer announces hiring freeze", SignalType.HIRING_FREEZE),
        ("Example Grocer has frozen hiring across teams", SignalType.HIRING_FREEZE),
        ("Example Grocer froze campus recruitment last week", SignalType.HIRING_FREEZE),
        ("Example Grocer is freezing all new hiring", SignalType.HIRING_FREEZE),
        ("Example Grocer freeze on recruitment continues", SignalType.HIRING_FREEZE),
        ("Example Grocer shuts operations in nine cities", SignalType.SHUTDOWN),
        ("Example Grocer to shut down", SignalType.SHUTDOWN),
        ("Example Grocer faces cash crunch", SignalType.FUNDING_TROUBLE),
    ],
)
def test_risk_signals(title, signal):
    got = classify(title)
    assert got.relevant and got.supports_risk
    assert got.signal_type is signal


@pytest.mark.parametrize(
    "title",
    [
        "Example Grocer says it will honour all offers",
        "Example Grocer will honor all campus offers, says CEO",
        "No layoffs at Example Grocer, says founder",
        "Example Grocer denies layoffs",
        "Example Grocer denies reports of a hiring freeze",
        "Example Grocer rules out job cuts this year",
        "Example Grocer calls layoff rumours baseless",
        "Example Grocer: no offers have been revoked",
        "Example Grocer says onboarding is on track",
        "Example Grocer has not delayed joining dates",
    ],
)
def test_negations_and_reassurances_do_not_support_risk(title):
    got = classify(title)
    assert got.relevant
    assert not got.supports_risk, got.reason
    assert got.signal_type is SignalType.COMPANY_STATEMENT


def test_real_risk_survives_a_reassurance_in_the_same_headline():
    got = classify("Example Grocer cuts 500 jobs but will honour all campus offers")
    assert got.supports_risk and got.signal_type is SignalType.LAYOFFS
    assert "reassurance" in got.reason


def test_phrases_that_only_look_like_denials_are_still_risk():
    for title, signal in (
        ("There is no end to layoffs at Example Grocer", SignalType.LAYOFFS),
        ("Example Grocer lays off 200 months after saying no layoffs", SignalType.LAYOFFS),
        ("Example Grocer has not yet onboarded its 2024 freshers", SignalType.ONBOARDING_DELAY),
    ):
        got = classify(title)
        assert got.supports_risk and got.signal_type is signal, title


def test_a_broken_promise_is_a_revoked_offer():
    for title in (
        "Example Grocer will not honour campus offers",
        "Example Grocer fails to honour offers made to 2025 batch",
    ):
        got = classify(title)
        assert got.supports_risk and got.signal_type is SignalType.OFFER_REVOKED, title


def test_most_specific_signal_wins():
    got = classify("After layoffs, Example Grocer revokes campus offers")
    assert got.signal_type is SignalType.OFFER_REVOKED


def test_result_about_another_company_is_not_relevant():
    got = classify("Other Mart lays off 500 employees", "The retailer shut three offices.")
    assert not got.relevant and not got.supports_risk


def test_name_must_match_as_a_whole_word():
    assert not classify("Example Grocery Bank lays off 500").relevant
    assert not classify("Counterexample Grocer lays off 500").relevant


def test_risk_at_a_rival_is_not_pinned_on_our_company():
    got = classify(
        "Other Mart lays off 500 employees",
        "Other Mart cut a fifth of its staff on Monday. Rivals are different. "
        "Example Grocer opened two new warehouses last month.",
    )
    assert got.relevant and not got.supports_risk
    assert got.signal_type is SignalType.OTHER


def test_snippet_sentence_that_names_the_company_counts():
    got = classify(
        "Startup layoffs continue in 2025",
        "Example Grocer is the latest. The company has laid off 300 staff.",
    )
    assert got.supports_risk and got.signal_type is SignalType.LAYOFFS


def test_aliases_and_legal_suffixes():
    assert classify("ExGrocer lays off 300", aliases=("ExGrocer",)).supports_risk
    assert not classify("ExGrocer lays off 300").relevant
    # "Pvt Ltd" is stripped from the company name before matching
    assert classify("Example Grocer lays off 300").relevant


def test_hiring_news_and_plain_mentions():
    assert classify("Example Grocer to hire 500 freshers").signal_type is SignalType.HIRING_ACTIVE
    plain = classify("Example Grocer opens a new warehouse")
    assert plain.relevant and plain.signal_type is SignalType.OTHER and not plain.supports_risk


def test_registry_is_the_extension_point():
    assert isinstance(get_classifier("keyword"), KeywordClassifier)
    assert set(CLASSIFIERS) == {"keyword"}  # no model-calling classifier ships
    with pytest.raises(ValueError, match="unknown classifier"):
        get_classifier("llm")
