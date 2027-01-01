# OfferKavach

Warns a college placement office when a recruiter may delay or cancel campus offers, with proof,
and helps prepare a backup before it is too late.

- Design: `docs/superpowers/specs/2026-12-31-offerkavach-v1-design.md`
- Research behind the idea: `docs/research/evidence.md`

| Folder | What |
| --- | --- |
| `backend/` | FastAPI API, worker and the Deep Agents investigation agent (Python, uv) |
| `frontend/` | Next.js dashboard for the placement officer |
| `infra/` | Terraform for AWS |

## Run everything locally

Needs Docker. No API key or cloud account is required: the defaults use a fake web-data provider,
log emails to the console, and use a rule-based stand-in for the model (`AGENT_MODEL=demo`, which
does no AI analysis and labels its output as such).

```
make up
SEED_PASSWORD='choose-a-long-password' make seed args='--college "My College" --email you@college.example --name "Your Name"'
```

Then open http://localhost:3000, sign in, and upload a sheet (template on the upload page). The
fake provider knows five invented companies, for example `Nimbus Kart` (risky), `Zentrix Labs`
(mixed) and `Harbourline Analytics` (calm). To trigger an alert, either press "Check now" on a
company page or simulate a change from the provider:

```
docker compose exec api python -m offerkavach.monitoring.simulate "Nimbus Kart" --api http://localhost:8000
```

Approve the drafted email on the alert page; it appears in `make logs` as
`EMAIL (console, not sent)`.

To use the real pieces, set them before `make up`:

| Setting | For |
| --- | --- |
| `AGENT_MODEL=anthropic:claude-sonnet-5-6` and `ANTHROPIC_API_KEY` | real investigations |
| `WEB_PROVIDER=contextdev` and `CONTEXTDEV_API_KEY` | real news and page monitoring (webhooks need a public `PUBLIC_API_BASE_URL`) |

The dashboard alone, on sample data with no backend: `cd frontend && pnpm install && API_MOCK=1 pnpm dev`
(any email, password `demo`).

## Testing

`make help` lists every command. The main ones:

| Command | What it runs |
| --- | --- |
| `make install` | Installs backend and dashboard dependencies |
| `make test` | All unit tests: no network, Docker or API keys needed |
| `make test-backend t=tests/api` | One area of the backend (`test-api`, `test-agent`, `test-providers`, `test-backtest` are shortcuts) |
| `make test-e2e` | The full flow in Docker, offline: upload, alert, approve, exactly one email |
| `make test-infra` | Terraform format, validate and a mocked plan; touches no cloud account |
| `make check` | Lint, formatting, all unit tests and the dashboard build, as CI does |

More: `docs/deploy.md` (AWS), `docs/backtest.md` (does news warn early enough?),
`backend/offerkavach/providers/README.md` (adding Exa or Firecrawl), `backend/offerkavach/agent/README.md` (the agent).

## Backend quick start

```
cd backend
uv sync
uv run pytest
uv run uvicorn offerkavach.main:app --reload
```
