"""The two subagents. Their prompts live in `prompts/`.

Both are read-only researchers: they get the three research tools and nothing else. They
never get `send_hr_email`, so no approval pause can start inside a subagent.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from deepagents import SubAgent
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.tools import BaseTool

from offerkavach.agent.prompts import load_prompt

EVIDENCE_GATHERER = "evidence-gatherer"
SKEPTIC = "skeptic"


def build_subagents(
    research_tools: Sequence[BaseTool],
    middleware_factory: Callable[[], list[AgentMiddleware]],
) -> list[SubAgent]:
    """`middleware_factory` returns fresh middleware per subagent (hidden file tools, limits)."""
    return [
        SubAgent(
            name=EVIDENCE_GATHERER,
            description=(
                "Searches news and the web for what changed at a company and returns dated, "
                "linked evidence for and against a risk to campus offers. Give it the company "
                "name, domain, what triggered the check, and today's date."
            ),
            system_prompt=load_prompt("evidence_gatherer"),
            tools=list(research_tools),
            middleware=middleware_factory(),
            interrupt_on={},
        ),
        SubAgent(
            name=SKEPTIC,
            description=(
                "Challenges the evidence: old news resurfacing, a different company with a "
                "similar name, layoffs in an unrelated unit or country, and company statements "
                "that offers stand. Give it the company name, domain and every evidence item "
                "with its URL and date."
            ),
            system_prompt=load_prompt("skeptic"),
            tools=list(research_tools),
            middleware=middleware_factory(),
            interrupt_on={},
        ),
    ]
