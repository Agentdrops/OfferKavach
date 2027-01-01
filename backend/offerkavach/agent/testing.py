"""A scripted chat model for tests and for key-free local runs. It never calls a network.

The main agent and its subagents share one model object, so one queue of responses drives
the whole run, in the order the model is called.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from offerkavach.contracts.ports import (
    ChangeNotification,
    MonitorHandle,
    MonitorSpec,
    ProviderError,
    ScrapedPage,
    SearchResult,
)
from offerkavach.providers.common import in_date_window


def tool_call(name: str, args: dict[str, Any], *, call_id: str | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "args": args,
        "id": call_id or f"call_{uuid.uuid4().hex[:12]}",
        "type": "tool_call",
    }


def ai(*calls: dict[str, Any], content: str = "") -> AIMessage:
    """An assistant turn with the given tool calls (or plain text when there are none)."""
    return AIMessage(content=content, tool_calls=list(calls))


class ScriptExhaustedError(AssertionError):
    """The agent asked the model for more turns than the script has."""


class ScriptedChatModel(BaseChatModel):
    """Returns queued messages in order and records what it was asked."""

    responses: list[AIMessage] = Field(default_factory=list)
    requests: list[list[BaseMessage]] = Field(default_factory=list)
    bound_tools: list[list[Any]] = Field(default_factory=list)
    model_name: str = "scripted"

    @property
    def _llm_type(self) -> str:
        return "scripted-chat-model"

    def queue(self, *messages: AIMessage) -> None:
        self.responses.extend(messages)

    @property
    def remaining(self) -> int:
        return len(self.responses)

    @staticmethod
    def _tool_name(tool: Any) -> str:
        if isinstance(tool, dict):
            return tool.get("name") or tool.get("function", {}).get("name", "?")
        return getattr(tool, "name", None) or getattr(tool, "__name__", "?")

    @property
    def bound_tool_names(self) -> list[list[str]]:
        """Tool names offered to the model, one list per `bind_tools` call."""
        return [[self._tool_name(t) for t in tools] for tools in self.bound_tools]

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedChatModel:
        self.bound_tools.append(list(tools))
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.requests.append(list(messages))
        if not self.responses:
            raise ScriptExhaustedError(
                f"scripted model has no response left for call {len(self.requests)}"
            )
        return ChatResult(generations=[ChatGeneration(message=self.responses.pop(0))])


class StubWebProvider:
    """A `WebIntelProvider` with canned answers. Set `fail` to make a method raise."""

    name = "stub"

    def __init__(
        self,
        *,
        news: list[SearchResult] | None = None,
        web: list[SearchResult] | None = None,
        pages: dict[str, str] | None = None,
    ) -> None:
        self.news = news or []
        self.web = web or []
        self.pages = pages or {}
        self.fail: dict[str, ProviderError] = {}
        self.calls: list[tuple[str, str]] = []

    def _call(self, method: str, arg: str) -> None:
        self.calls.append((method, arg))
        if method in self.fail:
            raise self.fail[method]

    def search_news(
        self,
        query: str,
        *,
        since: date | None = None,
        until: date | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        self._call("search_news", query)
        return [r for r in self.news if in_date_window(r.published_at, since, until)][:limit]

    def search_web(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        self._call("search_web", query)
        return self.web[:limit]

    def scrape(self, url: str) -> ScrapedPage:
        self._call("scrape", url)
        if url not in self.pages:
            raise ProviderError(f"no page at {url}")
        return ScrapedPage(
            url=url, title=f"Page {url}", markdown=self.pages[url], fetched_at=datetime.now(UTC)
        )

    def create_monitor(self, spec: MonitorSpec) -> MonitorHandle:
        return MonitorHandle(external_id=f"stub-{uuid.uuid4().hex[:8]}")

    def delete_monitor(self, external_id: str) -> None:
        return None

    def verify_webhook(self, headers: Mapping[str, str], body: bytes, secret: str) -> bool:
        return True

    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> ChangeNotification | None:
        return None
