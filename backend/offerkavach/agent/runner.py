"""Runs one investigation thread. The worker calls these; LangGraph details stay here.

Life of a thread:

1. `run_investigation`: the agent researches and returns an `InvestigationResult`.
2. `propose_email`: the agent is asked to call `send_hr_email` with the draft. The call is
   listed in `interrupt_on`, so the graph pauses before the tool runs. The pause is saved in
   the checkpointer and can wait for days.
3. `decide_email`: the officer's decision resumes the graph. On approve or edit the tool
   runs with the approved fields and records them in state; `get_approved_email` reads them.
   On reject the tool never runs.

Nothing in this module sends email.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from offerkavach.agent.tools import SEND_HR_EMAIL
from offerkavach.contracts.domain import InvestigationResult

logger = logging.getLogger(__name__)

_MAX_REJECT_ROUNDS = 3

_NOT_YET = (
    "Not now. Finish the investigation and return the final result first. The system will "
    "ask you to propose the email afterwards."
)
_ONLY_ONE = "Only one email can be proposed per investigation. Do not call this tool again."


class AgentRunError(Exception):
    """The agent run ended in a way the worker cannot use. Not worth retrying as is."""


@dataclass(frozen=True)
class EmailFields:
    to: str
    subject: str
    body: str

    @classmethod
    def from_args(cls, args: dict[str, Any]) -> EmailFields:
        return cls(
            to=str(args.get("to") or "").strip(),
            subject=str(args.get("subject") or ""),
            body=str(args.get("body") or ""),
        )


def thread_config(thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": thread_id}}


def _pending_actions(agent: Any, thread_id: str) -> list[dict[str, Any]]:
    """Action requests waiting for a decision, in the order decisions must be given."""
    snapshot = agent.get_state(thread_config(thread_id))
    actions: list[dict[str, Any]] = []
    for interrupt in snapshot.interrupts:
        value = interrupt.value
        if isinstance(value, dict):
            actions.extend(value.get("action_requests") or [])
    return actions


def get_pending_email(agent: Any, thread_id: str) -> EmailFields | None:
    """The email waiting for the officer's decision, if the thread is paused on one."""
    for action in _pending_actions(agent, thread_id):
        if action.get("name") == SEND_HR_EMAIL:
            return EmailFields.from_args(action.get("args") or {})
    return None


def _resume(agent: Any, thread_id: str, decisions: list[dict[str, Any]]) -> dict[str, Any]:
    return agent.invoke(Command(resume={"decisions": decisions}), thread_config(thread_id))


def _reject_all(agent: Any, thread_id: str, reason: str) -> dict[str, Any] | None:
    """Reject whatever is pending, repeatedly if the model proposes again. Returns last output."""
    out: dict[str, Any] | None = None
    for _ in range(_MAX_REJECT_ROUNDS):
        actions = _pending_actions(agent, thread_id)
        if not actions:
            return out
        out = _resume(agent, thread_id, [{"type": "reject", "message": reason}] * len(actions))
    if _pending_actions(agent, thread_id):
        raise AgentRunError("the agent kept proposing an email after it was rejected")
    return out


def run_investigation(agent: Any, thread_id: str, brief: str) -> InvestigationResult:
    """Run the research phase on a new thread and return the structured result."""
    out = agent.invoke({"messages": [HumanMessage(content=brief)]}, thread_config(thread_id))
    # The prompt tells the model not to propose the email yet. If it does anyway, decline
    # and let it finish, so the result is saved before anything waits for approval.
    declined = _reject_all(agent, thread_id, _NOT_YET)
    if declined is not None:
        out = declined
    result = out.get("structured_response")
    if not isinstance(result, InvestigationResult):
        raise AgentRunError("the agent finished without a structured investigation result")
    return result


def propose_email(agent: Any, thread_id: str, draft: EmailFields) -> EmailFields:
    """Ask the agent to put `draft` up for approval. Returns the email that is now pending.

    Raises `AgentRunError` if the agent does not put it up after being asked twice.
    """
    request = (
        "System request: put the email to HR in front of the placement officer now. Call "
        f"`{SEND_HR_EMAIL}` exactly once with exactly these fields and call no other tool.\n"
        + json.dumps(asdict(draft), ensure_ascii=False, indent=2)
    )
    pending = None
    for attempt in (1, 2):
        agent.invoke({"messages": [HumanMessage(content=request)]}, thread_config(thread_id))
        pending = get_pending_email(agent, thread_id)
        if pending is not None:
            break
        logger.warning(
            "thread %s: the agent did not propose the email when asked (attempt %s)",
            thread_id,
            attempt,
        )
    if pending is None:
        # An alert with a draft that nobody can approve is worse than a failed one: the
        # officer would see buttons that cannot work. The findings are already saved.
        raise AgentRunError(
            "The email draft could not be put up for approval. The evidence was saved; use "
            "'Check now' on the company page to try again."
        )
    return pending


def decide_email(
    agent: Any,
    thread_id: str,
    *,
    approved: EmailFields | None,
    reject_reason: str = "The placement officer rejected this email. Do not send it.",
) -> bool:
    """Apply the officer's decision to the pending email. Returns False if nothing is pending.

    `approved` is the exact email the officer approved (None means reject). If it differs
    from what the agent proposed, the graph is resumed with an edit so the tool runs with
    the officer's fields. Any further proposal in the same turn, or after it, is rejected.
    """
    actions = _pending_actions(agent, thread_id)
    if not actions:
        return False
    decisions: list[dict[str, Any]] = []
    decided = False
    for action in actions:
        if approved is None or decided or action.get("name") != SEND_HR_EMAIL:
            reason = reject_reason if approved is None else _ONLY_ONE
            decisions.append({"type": "reject", "message": reason})
            continue
        decided = True
        if EmailFields.from_args(action.get("args") or {}) == approved:
            decisions.append({"type": "approve"})
        else:
            decisions.append(
                {
                    "type": "edit",
                    "edited_action": {"name": SEND_HR_EMAIL, "args": asdict(approved)},
                }
            )
    _resume(agent, thread_id, decisions)
    _reject_all(agent, thread_id, reject_reason if approved is None else _ONLY_ONE)
    return True


def get_approved_email(agent: Any, thread_id: str) -> EmailFields | None:
    """The email an officer approved on this thread: what `send_hr_email` ran with."""
    snapshot = agent.get_state(thread_config(thread_id))
    record = (snapshot.values or {}).get("approved_email")
    if not record:
        return None
    return EmailFields.from_args(record)
