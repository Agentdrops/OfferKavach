from datetime import UTC, datetime

import pytest
from agent_support import NEWS_URL, STATEMENT_URL
from langgraph.checkpoint.memory import InMemorySaver

from offerkavach.agent import build_agent
from offerkavach.agent.testing import ScriptedChatModel, StubWebProvider
from offerkavach.contracts.ports import SearchResult


@pytest.fixture
def provider():
    news = SearchResult(
        title="Acme delays onboarding",
        url=NEWS_URL,
        snippet="Acme has pushed joining dates for campus hires.",
        source_name="Example News",
        published_at=datetime(2026, 12, 20, tzinfo=UTC),
    )
    statement = SearchResult(title="Acme says offers stand", url=STATEMENT_URL, source_name="Acme")
    return StubWebProvider(
        news=[news],
        web=[statement],
        pages={NEWS_URL: "Acme has pushed joining dates.", STATEMENT_URL: "Offers stand."},
    )


@pytest.fixture
def model():
    return ScriptedChatModel()


@pytest.fixture
def agent(provider, model):
    return build_agent(provider=provider, model=model, checkpointer=InMemorySaver())
