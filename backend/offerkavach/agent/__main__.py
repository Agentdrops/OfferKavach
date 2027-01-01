"""Run one investigation from the command line, without the queue or the database.

    uv run python -m offerkavach.agent "Zentrix Labs" --domain zentrixlabs.example

Uses the provider from `WEB_PROVIDER` (the offline fake by default) and the model from
`AGENT_MODEL`, which needs that model provider's API key in the environment. Prints the
result and the email waiting for approval. Nothing is sent: this command has no sender.
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from offerkavach.agent import runner
from offerkavach.agent.builder import build_agent
from offerkavach.agent.runner import EmailFields


def investigate_once(
    company: str,
    *,
    domain: str | None = None,
    hr_email: str | None = None,
    reason: str = "manual check",
    provider: Any = None,
    model: Any = None,
) -> dict[str, Any]:
    """Run the research phase and the email proposal on a throwaway in-memory thread."""
    from langgraph.checkpoint.memory import InMemorySaver

    if provider is None:
        from offerkavach.providers.factory import get_provider

        provider = get_provider()
    agent = build_agent(provider=provider, model=model, checkpointer=InMemorySaver())
    thread_id = uuid.uuid4().hex
    brief = "\n".join(
        [
            "Investigate whether the campus offers from this company may be delayed or cancelled.",
            "",
            f"Today's date: {datetime.now(UTC).date().isoformat()}",
            f"Company: {company}",
            f"Domain: {domain or 'not known'}",
            f"HR email on file: {hr_email or 'none'}",
            "",
            f"Why this investigation started: {reason}",
        ]
    )
    result = runner.run_investigation(agent, thread_id, brief)
    pending = None
    if result.email_draft is not None:
        draft = EmailFields(
            to=(result.email_draft.to or hr_email or "").strip(),
            subject=result.email_draft.subject,
            body=result.email_draft.body,
        )
        pending = runner.propose_email(agent, thread_id, draft)
    return {
        "thread_id": thread_id,
        "result": result.model_dump(mode="json"),
        "email_waiting_for_approval": vars(pending) if pending else None,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m offerkavach.agent", description=__doc__)
    parser.add_argument("company", help="Company name, as on the offer sheet")
    parser.add_argument("--domain")
    parser.add_argument("--hr-email")
    parser.add_argument("--reason", default="manual check")
    args = parser.parse_args(argv)
    out = investigate_once(
        args.company, domain=args.domain, hr_email=args.hr_email, reason=args.reason
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
