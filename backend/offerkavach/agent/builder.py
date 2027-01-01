"""Builds the investigation deep agent. See README.md in this package for a map."""

from __future__ import annotations

import logging
from typing import Annotated, Any, NotRequired

from deepagents import (
    FilesystemMiddleware,
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    create_deep_agent,
    register_harness_profile,
)
from deepagents.backends import StateBackend
from deepagents.graph import DeepAgentState
from langchain.agents.middleware import InterruptOnConfig, ModelCallLimitMiddleware
from langchain.agents.middleware.types import AgentMiddleware
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from offerkavach.agent.demo import DEMO_MODEL, DemoChatModel
from offerkavach.agent.prompts import load_prompt
from offerkavach.agent.subagents import build_subagents
from offerkavach.agent.tools import (
    SEND_HR_EMAIL,
    build_backup_leads_tool,
    build_research_tools,
    build_send_hr_email_tool,
)
from offerkavach.config import get_settings
from offerkavach.contracts.domain import InvestigationResult
from offerkavach.contracts.ports import WebIntelProvider

logger = logging.getLogger(__name__)

# The only built-in file tools the model may see. They read the agent's own scratch state
# (for example a long tool result the harness moved out of the conversation). The shell,
# write, edit and delete tools are not built at all, so they cannot be called either.
VISIBLE_FILE_TOOLS = ["ls", "read_file", "glob", "grep"]
HIDDEN_BUILTIN_TOOLS = frozenset({"execute", "write_file", "edit_file", "delete"})

# Ceilings on model calls in one run, so a confused run stops instead of looping.
MAIN_MODEL_CALL_LIMIT = 40
SUBAGENT_MODEL_CALL_LIMIT = 30

EMAIL_INTERRUPT: InterruptOnConfig = {
    "allowed_decisions": ["approve", "edit", "reject"],
    "description": (
        "Email to the company's HR. Nothing is sent until a placement officer approves it."
    ),
}


def _last(_old: Any, new: Any) -> Any:
    return new


class InvestigationState(DeepAgentState):
    """Adds the record `send_hr_email` leaves when an approved call runs."""

    approved_email: NotRequired[Annotated[dict[str, Any] | None, _last]]


def _resolve_model(model: str | BaseChatModel | None, provider: WebIntelProvider) -> BaseChatModel:
    if isinstance(model, BaseChatModel):
        return model
    name = model or get_settings().agent_model
    if name == DEMO_MODEL:
        return DemoChatModel(provider=provider)
    return init_chat_model(name)


def _provider_key(model: BaseChatModel) -> str:
    """The provider name Deep Agents uses to look up a harness profile for a model object."""
    provider = model._get_ls_params().get("ls_provider")
    if not provider:
        raise ValueError(
            f"cannot tell the provider of {type(model).__name__}; it is needed to configure "
            "the agent harness"
        )
    return provider


def _configure_harness(model: BaseChatModel) -> None:
    """Register harness settings for this model's provider.

    Deep Agents has no `create_deep_agent` argument for two things we need, only harness
    profiles, which are process-wide and keyed by provider:

    - no auto-added `general-purpose` subagent. It would inherit every main-agent tool,
      including `send_hr_email`.
    - `excluded_tools`: a second guard, on top of the `FilesystemMiddleware` allowlist,
      that strips the shell and file-changing tools from every model request.

    Registering again merges with what is there, so calling this on every build is safe.
    """
    register_harness_profile(
        _provider_key(model),
        HarnessProfile(
            general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
            excluded_tools=HIDDEN_BUILTIN_TOOLS,
        ),
    )


def build_agent(
    *,
    provider: WebIntelProvider,
    model: str | BaseChatModel | None = None,
    checkpointer: Any = None,
):
    """Return the compiled investigation agent.

    Args:
        provider: Web intelligence adapter behind the search and read tools.
        model: Chat model or `provider:model` string. Defaults to `settings.agent_model`.
        checkpointer: LangGraph checkpointer. Defaults to the one chosen by
            `settings.agent_checkpointer`. One is always required: the email approval pause
            is stored in it.
    """
    if checkpointer is None:
        from offerkavach.agent.checkpointer import get_checkpointer

        checkpointer = get_checkpointer()

    chat_model = _resolve_model(model, provider)
    _configure_harness(chat_model)

    backend = StateBackend()

    def files() -> FilesystemMiddleware:
        return FilesystemMiddleware(backend=backend, tools=list(VISIBLE_FILE_TOOLS))

    def subagent_middleware() -> list[AgentMiddleware]:
        return [files(), ModelCallLimitMiddleware(run_limit=SUBAGENT_MODEL_CALL_LIMIT)]

    research_tools = build_research_tools(provider)
    tools = [*research_tools, build_backup_leads_tool(provider), build_send_hr_email_tool()]

    return create_deep_agent(
        model=chat_model,
        tools=tools,
        system_prompt=load_prompt("main"),
        subagents=build_subagents(research_tools, subagent_middleware),
        middleware=[files(), ModelCallLimitMiddleware(run_limit=MAIN_MODEL_CALL_LIMIT)],
        backend=backend,
        interrupt_on={SEND_HR_EMAIL: EMAIL_INTERRUPT},
        response_format=InvestigationResult,
        state_schema=InvestigationState,
        checkpointer=checkpointer,
        name="offer-investigator",
    )
