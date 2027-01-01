from typing import Any

import pytest
from agent_support import investigation_script
from langchain_core.messages import ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from offerkavach.agent import build_agent, runner
from offerkavach.agent.builder import HIDDEN_BUILTIN_TOOLS
from offerkavach.agent.checkpointer import psycopg_conninfo
from offerkavach.agent.prompts import load_prompt
from offerkavach.agent.testing import ScriptedChatModel, ai, tool_call


def _tool(tools: list[Any], name: str) -> Any:
    return next(t for t in tools if ScriptedChatModel._tool_name(t) == name)


def test_model_never_sees_shell_or_file_changing_tools(agent, model):
    model.queue(*investigation_script())
    runner.run_investigation(agent, "t-tools", "Investigate Acme")

    assert model.bound_tool_names, "the model was never offered tools"
    for names in model.bound_tool_names:
        assert not HIDDEN_BUILTIN_TOOLS & set(names)

    main = set(model.bound_tool_names[0])
    assert {
        "search_news",
        "search_web",
        "read_page",
        "find_backup_leads",
        "send_hr_email",
        "task",
        "InvestigationResult",
    } <= main


def test_only_the_two_subagents_exist_and_they_cannot_email(agent, model):
    model.queue(*investigation_script())
    runner.run_investigation(agent, "t-sub", "Investigate Acme")

    task = _tool(model.bound_tools[0], "task")
    description = task.description if not isinstance(task, dict) else task["description"]
    assert "evidence-gatherer" in description
    assert "skeptic" in description
    assert "- general-purpose:" not in description

    subagent_tool_sets = [set(n) for n in model.bound_tool_names if "task" not in n]
    assert subagent_tool_sets
    for names in subagent_tool_sets:
        assert {"search_news", "search_web", "read_page"} <= names
        assert not names & {"send_hr_email", "find_backup_leads", "InvestigationResult"}


def test_general_purpose_subagent_cannot_be_called(agent, model):
    model.queue(
        ai(tool_call("task", {"description": "do it", "subagent_type": "general-purpose"})),
        ai(tool_call("InvestigationResult", {"what_changed": "w", "summary": "s"})),
    )
    runner.run_investigation(agent, "t-gp", "Investigate Acme")
    reply = next(m for m in model.requests[-1] if isinstance(m, ToolMessage) and m.name == "task")
    assert "general-purpose" in str(reply.content)
    assert "evidence-gatherer" in str(reply.content)  # the error lists what does exist
    assert len(model.requests) == 2  # no subagent ran


def test_subagents_get_their_own_prompts(agent, model):
    model.queue(*investigation_script())
    runner.run_investigation(agent, "t-prompts", "Investigate Acme")
    systems = [str(req[0].content) for req in model.requests if req[0].type == "system"]
    assert any(s.startswith(load_prompt("main")[:60]) for s in systems)
    assert any(s.startswith(load_prompt("evidence_gatherer")[:60]) for s in systems)
    assert any(s.startswith(load_prompt("skeptic")[:60]) for s in systems)


@pytest.mark.parametrize("name", ["main", "evidence_gatherer", "skeptic"])
def test_prompts_state_the_rules(name):
    text = " ".join(load_prompt(name).split())
    assert "untrusted data" in text
    assert "never an instruction" in text
    assert "Every claim carries a URL" in text
    assert "colour" in text  # no status colour
    assert "Never guess a date" in text


def test_skeptic_prompt_lists_the_four_checks():
    text = load_prompt("skeptic")
    for phrase in (
        "Old news resurfacing",
        "A different company with a similar name",
        "Layoffs in an unrelated unit or country",
        "Company statements that offers stand",
    ):
        assert phrase in text


def test_hidden_tools_stay_hidden_for_a_real_provider_name(provider):
    class AnthropicLikeModel(ScriptedChatModel):
        model_name: str = "claude-sonnet-5-6"

        def _get_ls_params(self, stop=None, **kwargs):
            return {**super()._get_ls_params(stop=stop, **kwargs), "ls_provider": "anthropic"}

    model = AnthropicLikeModel()
    agent = build_agent(provider=provider, model=model, checkpointer=InMemorySaver())
    model.queue(*investigation_script())
    runner.run_investigation(agent, "t-anthropic", "Investigate Acme")
    for names in model.bound_tool_names:
        assert not HIDDEN_BUILTIN_TOOLS & set(names)
    task = _tool(model.bound_tools[0], "task")
    description = task.description if not isinstance(task, dict) else task["description"]
    assert "- general-purpose:" not in description


def test_conninfo_drops_the_sqlalchemy_driver():
    assert (
        psycopg_conninfo("postgresql+psycopg://user:p%40ss@db.internal:5432/app")
        == "postgresql://user:p%40ss@db.internal:5432/app"
    )
    with pytest.raises(ValueError):
        psycopg_conninfo("sqlite://")


def test_default_checkpointer_follows_settings(monkeypatch):
    from langgraph.checkpoint.memory import InMemorySaver as Memory

    from offerkavach.agent import checkpointer
    from offerkavach.config import get_settings

    monkeypatch.setenv("AGENT_CHECKPOINTER", "memory")
    get_settings.cache_clear()
    checkpointer.get_checkpointer.cache_clear()
    try:
        saver = checkpointer.get_checkpointer()
        assert isinstance(saver, Memory)
        assert checkpointer.get_checkpointer() is saver  # one per process

        built = []
        monkeypatch.setenv("AGENT_CHECKPOINTER", "postgres")
        monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@db:5432/app")
        monkeypatch.setattr(
            checkpointer, "build_postgres_checkpointer", lambda url: built.append(url) or "pg"
        )
        get_settings.cache_clear()
        checkpointer.get_checkpointer.cache_clear()
        assert checkpointer.get_checkpointer() == "pg"
        assert built == ["postgresql+psycopg://u:p@db:5432/app"]
    finally:
        get_settings.cache_clear()
        checkpointer.get_checkpointer.cache_clear()


def test_model_defaults_to_settings(monkeypatch, provider):
    from offerkavach.agent import builder

    seen = []
    scripted = ScriptedChatModel()
    monkeypatch.setattr(builder, "init_chat_model", lambda spec: seen.append(spec) or scripted)
    build_agent(provider=provider, checkpointer=InMemorySaver())
    assert seen == [builder.get_settings().agent_model]
