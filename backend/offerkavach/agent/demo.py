"""A stand-in for the language model, for running the whole product offline.

`AGENT_MODEL=demo` selects it. It uses no AI and calls no outside service: it searches the
configured web provider once, sorts the results with the backtest's keyword rules, and writes a
fixed email. It exists so the flow (change, alert, review, approval, send) can be shown and
tested end to end without an API key. Its summaries are not analysis and it is refused in prod.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from offerkavach.agent.tools import SEND_HR_EMAIL
from offerkavach.backtest.classifier import KeywordClassifier
from offerkavach.contracts.domain import EmailDraft, EvidenceItem, InvestigationResult
from offerkavach.contracts.ports import ProviderError, WebIntelProvider

DEMO_MODEL = "demo"
_EMAIL_REQUEST = "System request: put the email"
_LABEL = "[Offline demo, no AI analysis]"


def _field(brief: str, name: str) -> str | None:
    match = re.search(rf"^{re.escape(name)}:\s*(.+)$", brief, flags=re.MULTILINE)
    value = match.group(1).strip() if match else ""
    return value if value and value not in {"none", "not known"} else None


class DemoChatModel(BaseChatModel):
    """Rule-based replies in the shape the investigation agent expects from a model."""

    provider: Any  # WebIntelProvider
    model_name: str = DEMO_MODEL

    @property
    def _llm_type(self) -> str:
        return "offline-demo-model"

    def bind_tools(self, tools: Any, **kwargs: Any) -> DemoChatModel:
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._reply(messages))])

    def _reply(self, messages: list[BaseMessage]) -> AIMessage:
        if isinstance(messages[-1], ToolMessage):
            return AIMessage(content="Done.")
        request = next((m for m in reversed(messages) if isinstance(m, HumanMessage)), None)
        text = str(request.content) if request is not None else ""
        if text.startswith(_EMAIL_REQUEST):
            fields = json.loads(text[text.index("{") :])
            return _call(SEND_HR_EMAIL, fields)
        return _call(InvestigationResult.__name__, self._investigate(text).model_dump(mode="json"))

    def _investigate(self, brief: str) -> InvestigationResult:
        company = _field(brief, "Company") or "the company"
        provider: WebIntelProvider = self.provider
        try:
            results = provider.search_news(
                company, since=date.today() - timedelta(days=180), limit=8
            )
        except ProviderError as exc:
            results = []
            problem = f" The news search failed: {exc}."
        else:
            problem = ""

        classifier = KeywordClassifier()
        evidence: list[EvidenceItem] = []
        for item in results:
            verdict = classifier.classify(item, company=company)
            if not verdict.relevant:
                continue
            evidence.append(
                EvidenceItem(
                    signal_type=verdict.signal_type,
                    title=item.title,
                    url=item.url,
                    source_name=item.source_name or "Unknown source",
                    snippet=item.snippet or item.title,
                    published_at=item.published_at,
                    supports_risk=verdict.supports_risk,
                )
            )
        risky = [e for e in evidence if e.supports_risk]
        calm = [e for e in evidence if not e.supports_risk]
        if risky:
            what_changed = f"{len(risky)} recent report(s) about {company} point to possible risk."
        else:
            what_changed = f"No recent report about {company} points to risk."
        return InvestigationResult(
            what_changed=f"{_LABEL} {what_changed}",
            summary=(
                f"{_LABEL} Found {len(evidence)} recent item(s) about {company}: {len(risky)} "
                f"pointing to risk and {len(calm)} pointing away from it.{problem}"
            ),
            evidence=evidence,
            counter_arguments=[f"{e.source_name}: {e.title}" for e in calm],
            email_draft=EmailDraft(
                to=_field(brief, "HR email on file"),
                subject=f"Confirming joining dates for our students - {company}",
                body=(
                    f"Dear {company} HR team,\n\n"
                    "We are writing from the placement office to confirm the joining dates for "
                    "the students who hold offers from you this season. Could you confirm that "
                    "the dates in the offer letters still stand, and let us know of any change "
                    "as early as possible so that we can plan with the students?\n\n"
                    "Thank you,\nPlacement Office"
                ),
            )
            if risky
            else None,
        )


def _call(name: str, args: dict[str, Any]) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"demo-{name}"}])
