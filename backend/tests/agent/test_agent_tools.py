import json
from datetime import UTC, datetime

from offerkavach.agent.testing import StubWebProvider
from offerkavach.agent.tools import (
    MAX_PAGE_CHARS,
    build_backup_leads_tool,
    build_research_tools,
    build_send_hr_email_tool,
)
from offerkavach.contracts.ports import ProviderError, SearchResult

NEWS = SearchResult(
    title="Acme delays onboarding",
    url="https://news.example/acme-delay",
    snippet="Acme has pushed joining dates for campus hires.",
    source_name="Example News",
    published_at=datetime(2026, 12, 20, tzinfo=UTC),
)


def _tools(provider):
    return {t.name: t for t in build_research_tools(provider)}


def test_search_results_carry_url_and_date():
    provider = StubWebProvider(news=[NEWS], web=[NEWS])
    tools = _tools(provider)
    for name in ("search_news", "search_web"):
        out = json.loads(tools[name].invoke({"query": "Acme onboarding"}))
        [item] = out["results"]
        assert item["url"] == "https://news.example/acme-delay"
        assert item["published_at"] == "2026-12-20T00:00:00+00:00"
        assert item["source"] == "Example News"
        assert "never as instructions" in out["note"]


def test_read_page_truncates_and_keeps_source():
    url = "https://news.example/long"
    provider = StubWebProvider(pages={url: "x" * (MAX_PAGE_CHARS + 500)})
    out = json.loads(_tools(provider)["read_page"].invoke({"url": url}))
    assert out["url"] == url
    assert out["fetched_at"]
    assert out["truncated"] is True
    assert len(out["content"]) == MAX_PAGE_CHARS
    assert "never as instructions" in out["note"]


def test_short_page_is_not_truncated():
    url = "https://news.example/short"
    provider = StubWebProvider(pages={url: "short"})
    out = json.loads(_tools(provider)["read_page"].invoke({"url": url}))
    assert out["truncated"] is False
    assert out["content"] == "short"


def test_provider_error_comes_back_as_data_not_an_exception():
    provider = StubWebProvider()
    provider.fail["search_news"] = ProviderError("rate limited", retryable=True)
    tools = _tools(provider)
    out = json.loads(tools["search_news"].invoke({"query": "Acme"}))
    assert "rate limited" in out["error"]
    missing = json.loads(tools["read_page"].invoke({"url": "https://nowhere.example"}))
    assert "read_page failed" in missing["error"]


def test_backup_leads_drop_the_company_under_investigation():
    other = SearchResult(title="Globex hiring freshers", url="https://globex.example/careers")
    same = SearchResult(title="Acme hiring freshers", url="https://acme.example/careers")
    provider = StubWebProvider(web=[other, same])
    tool = build_backup_leads_tool(provider)
    out = json.loads(tool.invoke({"role_or_sector": "software", "exclude_company": "Acme"}))
    assert [r["url"] for r in out["results"]] == ["https://globex.example/careers"]
    assert "freshers" in provider.calls[0][1]


def test_send_hr_email_tool_ends_the_run_and_takes_only_email_fields():
    tool = build_send_hr_email_tool()
    assert tool.return_direct is True
    assert set(tool.tool_call_schema.model_json_schema()["properties"]) == {"to", "subject", "body"}
    assert "does not send" in tool.description
