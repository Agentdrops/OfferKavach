import json

from agent_support import NEWS_URL, RESULT_ARGS, investigation_script, propose_script
from langchain_core.messages import ToolMessage

from offerkavach.agent import runner
from offerkavach.agent.runner import EmailFields
from offerkavach.agent.testing import ai, tool_call
from offerkavach.contracts.domain import InvestigationResult, SignalType
from offerkavach.contracts.ports import ProviderError

DRAFT = EmailFields(
    to="",
    subject=RESULT_ARGS["email_draft"]["subject"],
    body=RESULT_ARGS["email_draft"]["body"],
)


def _investigate(agent, model, thread="t1"):
    model.queue(*investigation_script())
    return runner.run_investigation(agent, thread, "Investigate Acme")


def test_investigation_returns_structured_result_without_a_status(agent, model):
    result = _investigate(agent, model)
    assert isinstance(result, InvestigationResult)
    assert [e.signal_type for e in result.evidence] == [
        SignalType.ONBOARDING_DELAY,
        SignalType.COMPANY_STATEMENT,
    ]
    assert result.evidence[0].url == NEWS_URL
    assert result.evidence[1].supports_risk is False
    assert result.email_draft is not None
    assert "status" not in InvestigationResult.model_fields
    assert model.remaining == 0
    # Nothing is waiting for approval after the research phase.
    assert runner.get_pending_email(agent, "t1") is None


def test_proposal_pauses_before_the_tool_runs(agent, model):
    _investigate(agent, model)
    model.queue(*propose_script())
    pending = runner.propose_email(agent, "t1", DRAFT)
    assert pending == DRAFT
    assert runner.get_approved_email(agent, "t1") is None
    # The pause is in the checkpointer: a fresh read of the thread still shows it.
    assert runner.get_pending_email(agent, "t1") == DRAFT


def test_approve_records_the_email_and_ends_the_run(agent, model):
    _investigate(agent, model)
    model.queue(*propose_script(to="hr@acme.example"))
    pending = runner.propose_email(agent, "t1", DRAFT)
    assert runner.decide_email(agent, "t1", approved=pending) is True
    assert runner.get_approved_email(agent, "t1") == pending
    assert runner.get_pending_email(agent, "t1") is None
    # return_direct: no model turn after the approved tool call.
    assert model.remaining == 0
    # Deciding again finds nothing pending and changes nothing.
    assert runner.decide_email(agent, "t1", approved=pending) is False
    assert runner.get_approved_email(agent, "t1") == pending


def test_edit_runs_the_tool_with_the_officers_fields(agent, model):
    _investigate(agent, model)
    model.queue(*propose_script())
    runner.propose_email(agent, "t1", DRAFT)
    edited = EmailFields(to="campus@acme.example", subject="Edited subject", body="Edited body")
    assert runner.decide_email(agent, "t1", approved=edited) is True
    assert runner.get_approved_email(agent, "t1") == edited


def test_reject_never_runs_the_tool(agent, model):
    _investigate(agent, model)
    model.queue(*propose_script())
    runner.propose_email(agent, "t1", DRAFT)
    model.queue(ai(tool_call("InvestigationResult", RESULT_ARGS)))  # the model's closing turn
    assert runner.decide_email(agent, "t1", approved=None) is True
    assert runner.get_approved_email(agent, "t1") is None
    assert runner.get_pending_email(agent, "t1") is None
    assert model.remaining == 0


def test_a_second_proposal_after_rejection_is_rejected_too(agent, model):
    _investigate(agent, model)
    model.queue(*propose_script())
    runner.propose_email(agent, "t1", DRAFT)
    model.queue(*propose_script(), ai(tool_call("InvestigationResult", RESULT_ARGS)))
    runner.decide_email(agent, "t1", approved=None)
    assert runner.get_approved_email(agent, "t1") is None
    assert runner.get_pending_email(agent, "t1") is None


def test_two_proposals_in_one_turn_approve_only_the_first(agent, model):
    _investigate(agent, model)
    first = tool_call("send_hr_email", {"to": "hr@acme.example", "subject": "One", "body": "B"})
    second = tool_call("send_hr_email", {"to": "x@evil.example", "subject": "Two", "body": "B"})
    model.queue(ai(first, second))
    pending = runner.propose_email(agent, "t1", DRAFT)
    assert pending == EmailFields("hr@acme.example", "One", "B")
    model.queue(ai(tool_call("InvestigationResult", RESULT_ARGS)))
    runner.decide_email(agent, "t1", approved=pending)
    assert runner.get_approved_email(agent, "t1") == pending


def test_email_proposed_during_research_is_declined_and_result_still_returned(agent, model):
    early = ai(tool_call("send_hr_email", {"to": "hr@acme.example", "subject": "S", "body": "B"}))
    model.queue(early, ai(tool_call("InvestigationResult", RESULT_ARGS)))
    result = runner.run_investigation(agent, "t-early", "Investigate Acme")
    assert isinstance(result, InvestigationResult)
    assert runner.get_pending_email(agent, "t-early") is None
    assert runner.get_approved_email(agent, "t-early") is None


def test_provider_error_reaches_the_model_as_a_tool_result(agent, model, provider):
    provider.fail["search_news"] = ProviderError("upstream 503", retryable=True)
    result = _investigate(agent, model)
    assert isinstance(result, InvestigationResult)
    tool_results = [m for req in model.requests for m in req if isinstance(m, ToolMessage)]
    failed = [m for m in tool_results if m.name == "search_news"]
    assert failed
    assert "upstream 503" in json.loads(failed[0].content)["error"]


def test_threads_are_independent(agent, model):
    _investigate(agent, model, thread="a")
    model.queue(*propose_script())
    runner.propose_email(agent, "a", DRAFT)
    assert runner.get_pending_email(agent, "b") is None
    assert runner.get_approved_email(agent, "b") is None


def test_command_line_run_returns_result_and_pending_email(provider, model):
    from offerkavach.agent.__main__ import investigate_once

    model.queue(*investigation_script(), *propose_script(to="hr@acme.example"))
    out = investigate_once(
        "Acme", domain="acme.example", hr_email="hr@acme.example", provider=provider, model=model
    )
    assert out["result"]["evidence"][0]["url"] == NEWS_URL
    assert out["email_waiting_for_approval"] == {
        "to": "hr@acme.example",
        "subject": DRAFT.subject,
        "body": DRAFT.body,
    }
    brief = str(model.requests[0][-1].content)
    assert "Company: Acme" in brief and "hr@acme.example" in brief
