# OfferKavach dashboard

The web dashboard for placement officers. It shows which recruiters may delay or cancel campus
offers, the proof behind each warning, and a drafted email to the company's HR that is sent only
after the officer approves it.

Next.js (App Router), TypeScript, Tailwind CSS, pnpm. Needs Node 24 and pnpm 12.

## Run it with sample data (no backend)

```bash
pnpm install
API_MOCK=1 pnpm dev
```

Open http://localhost:3000 and sign in with any email address and the password `demo`.

- All data is held in memory and resets when the server restarts.
- Changing the password on the Account page really changes it. Sign in with the new one until the
  server restarts, when it is `demo` again.
- Every company, publication and web address in the sample data is invented (they use the
  reserved `.example` domain), so evidence links do not open a real page.
- Approve, reject, dismiss, "Check now", recording an outcome and uploading a sheet all change the
  sample data. An approved email shows as "sending" for about 5 seconds before it shows as sent;
  a "Check now" takes about 9 seconds. No email is ever sent.
- Uploading a `.csv` is read for real, so you can try bad rows. An `.xlsx` gets a fixed sample answer.
- `API_MOCK=empty pnpm dev` starts as a college that has not uploaded a sheet yet, to see the
  first-visit screens.

## Run it against the real backend

```bash
pnpm install
API_BASE_URL=http://localhost:8000 pnpm dev
```

Sign in with an officer account that exists in the backend.

For a production build:

```bash
pnpm build
node .next/standalone/server.js   # after copying .next/static and public next to it, as the Dockerfile does
```

`next.config.ts` sets `output: "standalone"`; the Docker image depends on that.

## Environment variables

All are read on the server at run time. None is exposed to the browser. See `.env.example`.

| Name | Default | What it does |
| --- | --- | --- |
| `API_BASE_URL` | `http://localhost:8000` | Where the backend lives. `/api/v1` is added to it. |
| `API_MOCK` | off | `1` serves the built-in sample data. `empty` serves a college with no sheet uploaded. |
| `SESSION_COOKIE_NAME` | `placement_session` | Name of the sign-in cookie. |
| `SESSION_COOKIE_SECURE` | on in production | Set to `0` only when serving a production build over plain http (for example a local container), otherwise the browser may drop the cookie. |

## Scripts

| Command | What it does |
| --- | --- |
| `pnpm dev` | Start the development server |
| `pnpm build` | Production build (standalone output) |
| `pnpm start` | Serve the production build |
| `pnpm lint` | ESLint |
| `pnpm typecheck` | TypeScript, strict |
| `pnpm test` | Unit and component tests (Vitest) |

## How sign-in works

The browser never sees the API token.

1. The login form posts to `POST /api/auth/login` on this app. That route handler calls the
   backend's `/auth/login`, puts the returned JWT in a cookie (`httpOnly`, `SameSite=Lax`, `Secure`
   in production) and returns only the officer's details.
2. Pages are server components. They read the cookie and call the backend with
   `Authorization: Bearer <jwt>`.
3. Actions from the browser (upload, approve, reject, dismiss, check now, record outcome, change
   password, and the status check after a decision) go to `app/api/[...path]/route.ts`. It allows only a fixed list of
   paths, refuses posts that come from another site, and forwards the request with the token from
   the cookie. Errors come back as `{ "message": "...", "fields": { "<field>": "..." } }`.
4. `proxy.ts` (Next.js 16's name for middleware) sends visitors without a live cookie to `/login`.
   If the backend answers 401, the cookie is cleared and the officer is asked to sign in again.
5. `POST /api/auth/logout` clears the cookie.
6. The Account page changes the officer's password through `POST /api/auth/password`. The backend
   answers 401 both for a wrong current password and for an expired sign-in, so on a 401 the route
   asks the backend who is signed in: if that still works, the browser gets a message on the
   "Current password" field and the officer stays signed in.

## Layout

```
app/
  login/                 sign-in page
  (app)/                 signed-in screens: dashboard, upload, companies/[id], alerts, alerts/[id], account
  api/auth/login|logout  sets and clears the cookie
  api/[...path]/         allow-listed pass-through to the backend
components/              small accessible components (badges, evidence list, decision form, dialog)
lib/api/                 types for every response shape, the API client, error parsing
lib/mock/                in-memory backend and sample data for API_MOCK
lib/server/              cookie, config and page-loading helpers (server only)
lib/browser/             fetch helper for client components; remembers a decision in progress
lib/format/date.ts       dates as "14 Jun 2027", times in India time
lib/status.ts            labels, icons and meanings for statuses, alert states and signals
proxy.ts                 redirect to /login when signed out
```

## Things worth knowing

- **Statuses** are always an icon plus words, never colour alone. "No warning signs" always carries
  "This is not a guarantee." The wording lives in `lib/status.ts`.
- **After a decision** the backend keeps the alert in `awaiting_review` until the email has actually
  gone. The review page therefore remembers the decision for the browser tab (session storage),
  hides the buttons, and checks the alert every 3 seconds until the state changes.
- **Dates** are shown as `14 Jun 2027`. Date-only values (joining dates) are never shifted by time
  zone; timestamps are shown in India time (`lib/format/date.ts`).
- **Sheet size** is limited to 5 MB, the same as the backend. The figure lives in
  `lib/upload-limit.ts` and is used by the upload form, the pass-through route and the sample backend.
- **Evidence links** from the web are only rendered when they are `http` or `https`.
- `AGENTS.md` is written by `next dev`. It only points coding assistants at the Next.js docs bundled
  in `node_modules`.
