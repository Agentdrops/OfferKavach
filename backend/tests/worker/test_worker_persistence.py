from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from worker_support import NEWS_URL, STATEMENT_URL, result_args

from offerkavach.contracts.domain import AlertState, InvestigationResult, Status
from offerkavach.contracts.ports import ProviderError
from offerkavach.db.models import Alert, BackupLead, Company, Evidence
from offerkavach.services.investigations import persist_investigation, snapshot_key


def _alert(db, company, key="a1"):
    alert = Alert(
        college_id=company.college_id,
        company_id=company.id,
        idempotency_key=key,
        state=AlertState.INVESTIGATING.value,
    )
    db.add(alert)
    db.flush()
    return alert


def _persist(db, company, alert, result, **kwargs):
    return persist_investigation(db, company=company, alert=alert, result=result, **kwargs)


@pytest.fixture
def result():
    return InvestigationResult.model_validate(result_args())


def test_persists_everything(session_factory, company_id, provider, storage, status, result):
    now = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)
    with session_factory() as db:
        company = db.get(Company, company_id)
        alert = _alert(db, company)
        added = _persist(
            db,
            company,
            alert,
            result,
            storage=storage,
            provider=provider,
            recompute=status,
            now=now,
        )
        db.commit()

        assert [e.url for e in added] == [NEWS_URL, STATEMENT_URL]
        risk, statement = added
        assert (risk.signal_type, risk.supports_risk) == ("onboarding_delay", True)
        assert statement.supports_risk is False
        assert risk.alert_id == alert.id
        assert risk.published_at is not None

        # A saved copy of each page under a stable key.
        assert risk.snapshot_key == snapshot_key(company_id, NEWS_URL)
        saved = storage.objects[risk.snapshot_key].decode()
        assert NEWS_URL in saved
        assert "Acme has pushed joining dates." in saved

        assert alert.summary == result.summary
        assert alert.what_changed == result.what_changed
        assert alert.counter_arguments == result.counter_arguments
        assert alert.students_affected == 17
        assert alert.proposed_status == Status.ASK_HR.value
        assert alert.email_to == "hr@acme.example"  # draft had none: HR address on file
        assert alert.email_subject == result.email_draft.subject
        assert alert.state == AlertState.INVESTIGATING.value  # the worker owns the state
        [lead] = db.scalars(select(BackupLead)).all()
        assert (lead.alert_id, lead.company_name) == (alert.id, "Globex")


def test_address_on_file_wins_over_the_draft_recipient(session_factory, company_id, status):
    result = InvestigationResult.model_validate(result_args(to="campus@acme.example"))
    with session_factory() as db:
        company = db.get(Company, company_id)
        alert = _alert(db, company)
        _persist(db, company, alert, result, recompute=status)
        # The model's suggestion could come from a web page; the officer's own record is safer.
        assert alert.email_to == "hr@acme.example"


def test_no_draft_clears_the_email_fields(session_factory, company_id, status):
    result = InvestigationResult.model_validate(result_args(email=False))
    with session_factory() as db:
        company = db.get(Company, company_id)
        alert = _alert(db, company)
        _persist(db, company, alert, result, recompute=status)
        assert (alert.email_to, alert.email_subject, alert.email_body) == (None, None, None)


def test_evidence_is_unique_per_company_and_url(session_factory, company_id, status, result):
    with session_factory() as db:
        company = db.get(Company, company_id)
        first = _alert(db, company, "a1")
        _persist(db, company, first, result, recompute=status)
        db.commit()

        # A later investigation finds the same two pages plus one new one, listed twice.
        args = result_args()
        new = {**args["evidence"][0], "url": "https://other.example/layoffs", "title": "New"}
        args["evidence"] += [new, dict(new)]
        second = _alert(db, company, "a2")
        added = _persist(
            db, company, second, InvestigationResult.model_validate(args), recompute=status
        )
        db.commit()

        assert [e.url for e in added] == ["https://other.example/layoffs"]
        assert db.scalar(select(func.count()).select_from(Evidence)) == 3
        # The earlier rows keep their original alert.
        original = db.scalar(select(Evidence).where(Evidence.url == NEWS_URL))
        assert original.alert_id == first.id


def test_same_url_for_another_company_is_kept(session_factory, company_id, status, result):
    with session_factory() as db:
        company = db.get(Company, company_id)
        other = Company(college_id=company.college_id, name="Globex", name_key="globex")
        db.add(other)
        db.flush()
        _persist(db, company, _alert(db, company, "a1"), result, recompute=status)
        added = _persist(db, other, _alert(db, other, "a2"), result, recompute=status)
        assert len(added) == 2


def test_running_twice_for_one_alert_does_not_duplicate(
    session_factory, company_id, status, result
):
    with session_factory() as db:
        company = db.get(Company, company_id)
        alert = _alert(db, company)
        _persist(db, company, alert, result, recompute=status)
        _persist(db, company, alert, result, recompute=status)
        db.commit()
        assert db.scalar(select(func.count()).select_from(Evidence)) == 2
        assert db.scalar(select(func.count()).select_from(BackupLead)) == 1


def test_storage_failure_does_not_fail_the_investigation(
    session_factory, company_id, provider, storage, status, result
):
    storage.fail = True
    with session_factory() as db:
        company = db.get(Company, company_id)
        alert = _alert(db, company)
        added = _persist(
            db, company, alert, result, storage=storage, provider=provider, recompute=status
        )
        db.commit()
        assert len(added) == 2
        assert all(e.snapshot_key is None for e in added)
        assert alert.proposed_status == Status.ASK_HR.value


def test_unfetchable_page_still_gets_a_snapshot_of_the_quote(
    session_factory, company_id, provider, storage, status, result
):
    provider.fail["scrape"] = ProviderError("blocked")
    with session_factory() as db:
        company = db.get(Company, company_id)
        alert = _alert(db, company)
        added = _persist(
            db, company, alert, result, storage=storage, provider=provider, recompute=status
        )
        saved = storage.objects[added[0].snapshot_key].decode()
        assert "could not be fetched" in saved
        assert "Acme has pushed joining dates for campus hires." in saved


def test_proposed_status_comes_from_the_rules_not_the_agent(session_factory, company_id, result):
    status = pytest.importorskip("offerkavach.services.status")
    with session_factory() as db:
        company = db.get(Company, company_id)
        alert = _alert(db, company)
        _persist(db, company, alert, result, recompute=status.recompute_company_status)
        db.commit()
        # One risk item from one source: the fixed rules say ask_hr.
        assert alert.proposed_status == Status.ASK_HR.value
        assert db.get(Company, company_id).status == Status.ASK_HR.value


def test_url_saved_by_another_investigation_meanwhile_is_skipped_not_fatal(
    session_factory, company_id, status
):
    """The other run's row is invisible to our first read; the database key still catches it."""
    result = InvestigationResult.model_validate(result_args())
    url = result.evidence[0].url
    with session_factory() as db:
        company = db.get(Company, company_id)
        alert = _alert(db, company)
        original = db.scalars

        def scalars_then_race(*args, **kwargs):
            found = original(*args, **kwargs)
            if not getattr(scalars_then_race, "done", False):
                scalars_then_race.done = True
                db.add(
                    Evidence(
                        company_id=company.id, signal_type="other", title="t", url=url,
                        source_name="s", snippet="x",
                    )
                )  # fmt: skip
                db.flush()
            return found

        db.scalars = scalars_then_race
        added = _persist(db, company, alert, result, recompute=status)
        assert url not in [row.url for row in added]
        assert db.scalar(select(func.count()).select_from(Evidence).where(Evidence.url == url)) == 1
