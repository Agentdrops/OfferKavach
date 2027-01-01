"""Fakes and canned model scripts for the worker tests."""

from offerkavach.agent.testing import ai, tool_call
from offerkavach.contracts.domain import Job, JobType, Status
from offerkavach.contracts.ports import OutgoingEmail

NEWS_URL = "https://news.example/acme-delay"
STATEMENT_URL = "https://acme.example/press/offers-stand"
SUBJECT = "Request to confirm joining dates"
BODY = "Dear Acme HR, could you confirm the joining dates for our students?"


def result_args(*, email=True, to=None):
    return {
        "what_changed": "Fresher roles were removed from the careers page.",
        "summary": f"Example News reports Acme pushed joining dates ({NEWS_URL}).",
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
        "email_draft": {"to": to, "subject": SUBJECT, "body": BODY} if email else None,
        "backup_leads": [
            {"company_name": "Globex", "role": "Graduate engineer", "url": "https://globex.example"}
        ],
    }


def closing_turn():
    """The model's last turn after a rejection: it just returns the result again."""
    return ai(tool_call("InvestigationResult", result_args()))


def investigation_script(*, email=True, to=None, propose_to="hr@acme.example"):
    """Research with both subagents, the result, then (if there is a draft) the proposal."""
    script = [
        ai(tool_call("task", {"description": "Find it", "subagent_type": "evidence-gatherer"})),
        ai(tool_call("search_news", {"query": "Acme onboarding delay"})),
        ai(content=f"Acme delays onboarding, {NEWS_URL}, 2026-12-20, supports risk."),
        ai(tool_call("task", {"description": "Challenge it", "subagent_type": "skeptic"})),
        ai(tool_call("read_page", {"url": STATEMENT_URL})),
        ai(content=f"Company statement that offers stand: {STATEMENT_URL}"),
        ai(tool_call("InvestigationResult", result_args(email=email, to=to))),
    ]
    if email:
        script.append(
            ai(tool_call("send_hr_email", {"to": propose_to, "subject": SUBJECT, "body": BODY}))
        )
    return script


def investigate_job(company_id, key="inv-1", **payload):
    return Job(
        type=JobType.INVESTIGATE,
        idempotency_key=key,
        payload={"company_id": company_id, "change_event_id": None, "reason": "manual", **payload},
    )


def resume_job(alert_id, decision, key="res-1", **fields):
    return Job(
        type=JobType.RESUME,
        idempotency_key=key,
        payload={"alert_id": alert_id, "decision": decision, **fields},
    )


class RecordingSender:
    """An EmailSender that records sends and can be told to fail."""

    def __init__(self):
        self.sent: list[OutgoingEmail] = []
        self.failures: list[Exception] = []

    def send(self, email: OutgoingEmail) -> str:
        if self.failures:
            raise self.failures.pop(0)
        self.sent.append(email)
        return f"msg-{len(self.sent)}"


class DictStorage:
    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.fail = False

    def put(self, key, data, *, content_type="text/plain"):
        if self.fail:
            raise OSError("disk full")
        self.objects[key] = data

    def get(self, key):
        return self.objects[key]

    def url_for(self, key, *, expires_seconds=3600):
        return f"memory://{key}"


class StatusRecorder:
    """Stands in for `recompute_company_status`."""

    def __init__(self, status=Status.ASK_HR):
        self.status = status
        self.calls: list[str] = []

    def __call__(self, db, company_id, *, now=None):
        self.calls.append(company_id)
        return self.status
