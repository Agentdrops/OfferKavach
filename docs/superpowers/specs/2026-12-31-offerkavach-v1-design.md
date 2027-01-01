# OfferKavach v1 design

Date: 2026-12-31. Status: working contract for the v1 build.

## Intent

Warn a college placement office when a recruiter may delay or cancel campus offers, with proof,
and help the officer act: ask HR to confirm joining dates and line up backups.

Three rules that every part must keep:

1. Every alert shows its source. Evidence is always stored with its URL. A saved copy is kept
   as well: the page text when the page can be fetched, otherwise the source link and the quoted
   passage. If the copy itself cannot be stored, the evidence still shows its source link and
   the quoted passage, and only the link to a saved copy is missing. A failed copy never blocks
   the alert.
2. Nothing is sent without the officer's approval.
3. Alerts are private to the college. Every query is scoped by `college_id`.

The AI never picks the status colour. The agent returns structured evidence; `offerkavach/services/rules.py`
applies fixed rules.

## Non-goals for v1

Student logins, resume tools, job applications, offer-letter parsing, public company ratings,
multi-college data pooling.

## Approaches considered

| Approach | Trade-off | Decision |
| --- | --- | --- |
| LangSmith Managed Agents | Least ops; less control over DB, webhooks, hosting | Rejected by the owner |
| Deep Agents SDK, self-hosted on AWS | We run the worker and checkpointer; full control | Chosen |
| Plain LangGraph workflow, no harness | More control, more code for subagents, context and approvals | Not needed |

Web data comes from Context.dev today. It sits behind `WebIntelProvider` so Exa or Firecrawl can
replace it by adding one adapter and changing `WEB_PROVIDER`.

## Architecture

```
Context.dev monitor --webhook--> API (FastAPI) --job--> queue (SQS) --> worker
                                   |                                     |
                              Postgres (app tables + LangGraph checkpoints)
                                   |                                     |
                              dashboard (Next.js) <--- alert, evidence, email draft
```

- API: sheet upload, dashboard reads, webhook receiver, officer decisions.
- Worker: runs the deep agent for one company when a change fires. The agent pauses before sending
  email. The officer's decision is another job that resumes the same LangGraph thread.
- Rules engine: turns stored evidence into a status.
- Postgres: all state, including the LangGraph checkpointer so a paused run survives restarts.
- S3: uploaded sheets and evidence snapshots. An upload with at least one row that can be
  imported is stored under `uploads/<college_id>/` before it is imported. A file rejected for
  student-detail columns, or one with no usable row, is never stored.
- SES: outgoing email after approval.

## Repository layout and ownership

| Path | Contents |
| --- | --- |
| `backend/offerkavach/contracts/` | Shared types and protocols. Frozen; change only with a note in the PR |
| `backend/offerkavach/db/` | SQLAlchemy models, session, Alembic migrations |
| `backend/offerkavach/api/` | FastAPI routers |
| `backend/offerkavach/auth/` | Password hashing, JWT, current-officer dependency |
| `backend/offerkavach/services/` | Sheet import, rules engine, backup list, alert persistence |
| `backend/offerkavach/providers/` | `WebIntelProvider` adapters and factory |
| `backend/offerkavach/monitoring/` | Monitor sync and webhook-to-job handling |
| `backend/offerkavach/agent/` | Deep agent, subagents, tools, prompts |
| `backend/offerkavach/worker/` | Job loop and handlers |
| `backend/offerkavach/queue/` | `JobQueue` implementations and factory |
| `backend/offerkavach/email/` | `EmailSender` implementations and factory |
| `backend/offerkavach/backtest/` | CLI that replays past cases using only news before a cut-off date |
| `frontend/` | Next.js dashboard |
| `infra/` | Terraform for AWS, plus Dockerfiles and compose at the repo root |

## Status rules

Evidence counts if it was captured in the last `RULES_WINDOW_DAYS` (default 90).
"Strong" signal types: `layoffs`, `offer_revoked`, `onboarding_delay`, `hiring_freeze`, `shutdown`.
Sources are independent when their registrable domains differ.

| Status | Rule |
| --- | --- |
| `prepare_backup` (red) | At least 2 independent sources of risk evidence, at least 1 of them strong |
| `ask_hr` (amber) | Any risk evidence that does not meet red |
| `not_enough_info` (grey) | No risk evidence and fewer than `RULES_MIN_COVERAGE` (default 3) evidence items of any kind in the window |
| `no_warning_signs` (green) | Otherwise |

Each status change stores a one-line reason listing the evidence ids used.

## Jobs

JSON objects on the queue, each with `type` and `idempotency_key`.

| type | payload | handler |
| --- | --- | --- |
| `investigate` | `company_id`, `change_event_id` or null, `reason` | Run the agent, save evidence and alert, apply rules |
| `resume` | `alert_id`, `decision` (`approve`, `edit`, `reject`), optional `email_to`, `email_subject`, `email_body` | Resume the thread; send email on approve or edit |
| `sync_monitors` | `college_id` | Create or remove provider monitors to match companies |

Handlers must be safe to run twice with the same `idempotency_key`.

## HTTP API

Base path `/api/v1`. JSON. Auth is `Authorization: Bearer <jwt>` except login, health and webhooks.
All list and detail routes return only the caller's college's rows; another college's id gives 404.

| Method and path | Body | Returns |
| --- | --- | --- |
| `POST /auth/login` | `email`, `password` | `access_token`, `token_type`, `officer` |
| `POST /auth/password` | `current_password`, `new_password` | same as login, with a fresh token; tokens issued before the change stop working |
| `GET /auth/me` | | `officer` (`id`, `email`, `name`, `college_id`, `college_name`) |
| `POST /offers/upload` | multipart `file` (.csv or .xlsx) | `companies_created`, `offers_created`, `offers_updated`, `rows_skipped`, `errors[]` (`row`, `message`) |
| `GET /dashboard/summary` | | `counts` by status, `students_at_risk`, `open_alerts`, `next_joining_date` |
| `GET /companies` | query `status?` | list of `CompanySummary` |
| `GET /companies/{id}` | | `CompanyDetail` |
| `POST /companies/{id}/investigate` | | `202`, `job` accepted. Once a day per company; a failed check is run again |
| `GET /alerts` | query `state?` | list of `AlertSummary` |
| `GET /alerts/{id}` | | `AlertDetail` |
| `POST /alerts/{id}/decision` | `decision`, optional `email_to`, `email_subject`, `email_body` | `AlertDetail` |
| `POST /alerts/{id}/dismiss` | optional `note` | `AlertDetail` |
| `POST /offers/{id}/outcome` | `outcome`, optional `note` | `OfferOut` |
| `POST /webhooks/{provider}` | provider payload, signature verified | `200` |
| `GET /evidence/{id}/snapshot` | | saved copy as `text/plain` |
| `GET /healthz` | | `{"status":"ok"}` |

Sheet columns (header names, case-insensitive): `company`, `role`, `students`, `joining_date`
(ISO or DD/MM/YYYY), optional `domain`, `careers_url`, `hr_email` (the company's HR contact; when
present it is the recipient of the drafted email and wins over any address the agent proposes). No
student names are accepted; extra columns are ignored.

Response shapes:

- `CompanySummary`: `id`, `name`, `domain`, `status`, `status_reason`, `status_updated_at`,
  `students_total`, `next_joining_date`, `open_alerts`.
- `CompanyDetail`: `CompanySummary` plus `careers_url`, `offers[]` (`OfferOut`), `evidence[]`
  (`EvidenceOut`), `alerts[]` (`AlertSummary`).
- `OfferOut`: `id`, `company_id`, `role`, `student_count`, `joining_date`, `season`, `outcome`,
  `outcome_note`, `outcome_recorded_at`.
- `EvidenceOut`: `id`, `signal_type`, `title`, `url`, `source_name`, `snippet`, `published_at`,
  `captured_at`, `supports_risk`, `snapshot_url`.
- `AlertSummary`: `id`, `company_id`, `company_name`, `state`, `proposed_status`, `summary`,
  `students_affected`, `created_at`, `updated_at`.
- `AlertDetail`: `AlertSummary` plus `what_changed`, `counter_arguments[]`, `evidence[]`,
  `email_to`, `email_subject`, `email_body`, `backup_leads[]` (`company_name`, `role`, `url`, `note`),
  `decision_pending` (true from the officer's decision until the worker has acted; a different
  decision gets 409 meanwhile, and the same decision may be repeated; "the same" means the
  resulting `email_to`, `email_subject` and `email_body` equal the recorded ones) and `error` (why the last check or send did not go through; a
  decision that cannot be carried out reopens the alert with the reason here).
- `snapshot_url` is a full web address (S3) or the API path `/api/v1/evidence/{id}/snapshot`
  (local storage), which serves the saved copy as plain text to the officer's own college.
- A recorded decision is never taken back by the API. If its job cannot be confirmed as queued,
  the answer is 503 and the decision stays; repeating the same decision queues the job again
  and the worker acts once. Dismiss works the same way: a dismissed alert may be dismissed
  again to close its paused run.
- Uploads are refused when the workbook has content outside the first 100 columns or on a
  sheet after the first, since only the first sheet is read and the whole file is stored.

Enum values are the lowercase strings in `backend/offerkavach/contracts/domain.py`.

## Agent

One deep agent per investigation, built with `create_deep_agent`:

- Subagent `evidence-gatherer`: finds what changed and collects dated, linked evidence.
- Subagent `skeptic`: looks for reasons the finding is a false alarm (old news, another company
  with a similar name, layoffs in an unrelated unit, company statements that offers stand).
- Tools: `search_news`, `search_web`, `read_page` (all through `WebIntelProvider`), `find_backup_leads`,
  and `send_hr_email`, which is listed in `interrupt_on` with `approve`, `edit`, `reject`.
- Built-in shell and file-write tools are hidden from the model.
- Output: `InvestigationResult` from `offerkavach/contracts/domain.py`.
- Web pages are untrusted. Prompts tell the agent to treat page text as data, and the only tool
  with an outside effect is the gated email tool.
- Checkpointer: Postgres in production, in-memory in tests. Thread id is stored on the alert.

## Configuration

Environment variables, read in `offerkavach/config.py`. Local defaults need no cloud account:
`WEB_PROVIDER=fake`, `QUEUE_BACKEND=memory`, `EMAIL_BACKEND=console`, `STORAGE_BACKEND=local`.

## Left to the builder

Table and index details beyond the models, pagination, error copy, visual design of the dashboard,
Terraform module structure, test layout.
