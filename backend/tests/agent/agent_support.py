"""Canned model scripts for the agent tests."""

from offerkavach.agent.testing import ai, tool_call

NEWS_URL = "https://news.example/acme-delay"
STATEMENT_URL = "https://acme.example/press/offers-stand"

RESULT_ARGS = {
    "what_changed": "Fresher roles were removed from the careers page.",
    "summary": "Example News reports Acme pushed joining dates (https://news.example/acme-delay).",
    "evidence": [
        {
            "signal_type": "onboarding_delay",
            "title": "Acme delays onboarding",
            "url": NEWS_URL,
            "source_name": "Example News",
            "snippet": "Acme has pushed joining dates for campus hires.",
            "published_at": "2026-12-20T00:00:00+00:00",
            "supports_risk": True,
        },
        {
            "signal_type": "company_statement",
            "title": "Acme says offers stand",
            "url": STATEMENT_URL,
            "source_name": "Acme",
            "snippet": "All campus offers will be honoured.",
            "supports_risk": False,
        },
    ],
    "counter_arguments": [f"Acme says all campus offers will be honoured ({STATEMENT_URL})."],
    "email_draft": {
        "to": None,
        "subject": "Request to confirm joining dates",
        "body": "Dear Acme HR, could you confirm the joining dates for our students?",
    },
    "backup_leads": [
        {
            "company_name": "Globex",
            "role": "Graduate engineer",
            "url": "https://globex.example/jobs",
        }
    ],
}


def investigation_script(result_args=None):
    """Main delegates to both subagents, finds backups, then returns the result."""
    return [
        ai(tool_call("task", {"description": "Find it", "subagent_type": "evidence-gatherer"})),
        ai(tool_call("search_news", {"query": "Acme onboarding delay"})),
        ai(tool_call("read_page", {"url": NEWS_URL})),
        ai(content=f"Acme delays onboarding, {NEWS_URL}, 2026-12-20, supports risk."),
        ai(tool_call("task", {"description": "Challenge it", "subagent_type": "skeptic"})),
        ai(tool_call("search_web", {"query": "Acme statement campus offers"})),
        ai(content=f"Company statement that offers stand: {STATEMENT_URL}"),
        ai(tool_call("find_backup_leads", {"role_or_sector": "IT", "exclude_company": "Acme"})),
        ai(tool_call("InvestigationResult", result_args or RESULT_ARGS)),
    ]


def propose_script(to="", subject=None, body=None):
    draft = RESULT_ARGS["email_draft"]
    return [
        ai(
            tool_call(
                "send_hr_email",
                {"to": to, "subject": subject or draft["subject"], "body": body or draft["body"]},
            )
        )
    ]
