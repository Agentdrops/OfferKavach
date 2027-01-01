"""The offline stand-in model drives the real agent graph with no network and no key."""

from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver

from offerkavach.agent import runner
from offerkavach.agent.builder import build_agent
from offerkavach.agent.runner import EmailFields
from offerkavach.providers.fake import FakeProvider

BRIEF = """Investigate whether the campus offers from this company may be delayed or cancelled.

Today's date: 2027-01-01
Company: {name}
Domain: not known
Careers page: not known
HR email on file: {hr}
"""


def _agent():
    provider = FakeProvider()
    return build_agent(provider=provider, model="demo", checkpointer=InMemorySaver())


def test_risky_company_gets_sourced_evidence_a_draft_and_a_pause_for_approval():
    agent = _agent()
    result = runner.run_investigation(
        agent, "t-risky", BRIEF.format(name="Nimbus Kart", hr="hr@nimbuskart.example")
    )
    assert any(item.supports_risk for item in result.evidence)
    assert all(item.url.startswith("https://") for item in result.evidence)
    assert "no AI" in result.summary
    assert result.email_draft is not None and result.email_draft.to == "hr@nimbuskart.example"

    draft = EmailFields(to="hr@nimbuskart.example", subject="s", body="b")
    assert runner.propose_email(agent, "t-risky", draft) == draft
    runner.decide_email(agent, "t-risky", approved=draft)
    assert runner.get_approved_email(agent, "t-risky") == draft


def test_calm_company_gets_no_email_draft():
    result = runner.run_investigation(
        _agent(), "t-calm", BRIEF.format(name="Harbourline Analytics", hr="none")
    )
    assert not any(item.supports_risk for item in result.evidence)
    assert result.email_draft is None
