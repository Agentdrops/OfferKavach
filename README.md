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

## Backend quick start

```
cd backend
uv sync
uv run pytest
uv run uvicorn app.main:app --reload
```
