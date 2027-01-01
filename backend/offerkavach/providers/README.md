# Web-data providers

Everything the app knows about the outside web goes through `WebIntelProvider` in
`offerkavach/contracts/ports.py`. Callers get an adapter from `get_provider()` and never import one
directly.

| File | What it is |
| --- | --- |
| `fake.py` | In-memory provider with invented companies. The default (`WEB_PROVIDER=fake`). |
| `contextdev.py` | Context.dev adapter (`WEB_PROVIDER=contextdev`, needs `CONTEXTDEV_API_KEY`). |
| `polling.py` | `PollingMonitorMixin`: monitors for a provider that has none of its own. |
| `signing.py` | Timestamped HMAC check used for webhook signatures. |
| `common.py` | The `since` / `until` date rule. |
| `factory.py` | `get_provider()`. |

## Running offline with the fake

The fake never calls out, so its monitors never fire on their own. To trigger one against a
running local API, after uploading offers and letting the monitor sync run:

```
uv run python -m offerkavach.monitoring.simulate "Zentrix Labs" --summary "Layoffs reported"
```

This signs a change with the monitor's stored secret and POSTs it to `/api/v1/webhooks/fake`.
If two colleges have a company with that name, add `--college "<college name>"`.
The fake knows five invented companies (listed in `fake.py`); any other name returns no news.

## Rules every adapter must keep

- **Dates.** `search_news(since=, until=)` bounds are inclusive calendar days in India (IST).
  Ask the provider to filter if it can, then filter again with `common.in_date_window`. When
  `until` is set, drop results with no publish date. The backtest depends on this.
- **Errors.** Raise `ProviderError` for every provider failure. Set `retryable=True` for rate
  limits, timeouts and 5xx; `False` for bad input, bad credentials and no credit. Never put the
  API key in a message.
- **Retries.** Retry 429 and the transient server errors (500, 502, 503, 504, and 408) a
  bounded number of times with backoff, and honour `Retry-After`. Do not retry a 5xx that says
  the request can never work, such as 501 or 505. Do not blindly repeat a call that creates
  something unless the provider offers an idempotency key.
- **`find_monitors(name)`** is optional and not part of `WebIntelProvider`. When an adapter has
  it, `sync_monitors` calls it before every create and adopts a monitor that already carries
  the name, so a create whose response was lost does not become a second monitor. Return a
  `MonitorHandle` for each monitor with exactly that name; leave `webhook_secret` empty when the
  provider no longer reveals it, and sync will delete that monitor and create a fresh one. An
  adapter without it still works, but an ambiguous create failure can leave a duplicate.
- **`delete_monitor`** must succeed when the monitor is already gone.
- **`verify_webhook`** must use a constant-time comparison, reject a missing or stale
  signature, and never raise.
- **`parse_webhook`** returns `None` for anything that is not a detected change, and raises a
  non-retryable `ProviderError` for a body it cannot read. `external_event_id` must be the same
  when the provider re-sends the same event: the webhook route de-duplicates on it.
- **`MonitorHandle.webhook_secret`** is stored per monitor and used to verify its deliveries.
  Return one whenever `spec.webhook_url` is set. If the provider gives no secret for a monitor
  that has a webhook, delete the monitor and raise `ProviderError`: a monitor without a secret
  has every delivery refused.

## Adding a provider (Exa, Firecrawl, ...)

1. Create `offerkavach/providers/<name>.py` with a class that has `name = "<name>"` and all seven
   methods: `search_news`, `search_web`, `scrape`, `create_monitor`, `delete_monitor`,
   `verify_webhook`, `parse_webhook`. Keep every provider-specific path, field and header in
   that one file. `contextdev.py` is the model for HTTP, retries and errors.
2. Add a branch for it in `factory.py`.
3. Add the new value to the `web_provider` literal in `offerkavach/config.py`, with its settings
   (API key, base URL), and to `backend/.env.example`.
4. Write `<name>_harness()` in `tests/providers/provider_harnesses.py` and add it to
   `HARNESSES`. The contract tests in `tests/providers/test_provider_contract.py` then run
   against it unchanged. Mock its HTTP API with respx; tests must not reach the network.
5. Point the provider's webhooks (if it has them) at `/api/v1/webhooks/<name>`. The route and
   `sync_monitors` need no change: they use `provider.name`.
6. Switching a live deployment: monitors created by the old provider stay in the `monitors`
   table under the old provider name and keep running on the old provider's side. Delete them
   there (or run a sync with the old provider once, after removing offers) before switching.

## When a provider lacks something

| Missing | What to do |
| --- | --- |
| Date filter on news search | Ask for more results than `limit`, then filter with `in_date_window`. |
| News search | Use its web search with a news-leaning query, and keep only results that have a publish date when `until` is set. |
| Publish dates | Return `published_at=None`. Such results are dropped whenever `until` is set, so the backtest cannot use this provider. Say so in the adapter's docstring. |
| Page monitors or search monitors | Use `PollingMonitorMixin` (below). |
| Webhook signatures | Do not accept unsigned webhooks. Use the polling mixin, which signs its own deliveries. |

### Polling fallback for monitors

A provider with search and scrape but no monitors inherits `PollingMonitorMixin`:

```python
class ExaProvider(PollingMonitorMixin):
    name = "exa"

    def __init__(self, api_key: str, monitor_store: MutableMapping[str, PolledMonitor]) -> None:
        self.monitor_store = monitor_store
        ...

    def search_news(...): ...
    def search_web(...): ...
    def scrape(...): ...
```

The mixin then provides:

- `create_monitor`: makes an id and a signing secret and saves the spec in `monitor_store`.
  Nothing is created on the provider's side.
- `delete_monitor`, `verify_webhook`, `parse_webhook`.
- `poll_monitor(external_id)`: for a `search` monitor, runs `search_news` over the last two
  schedule intervals and compares result URLs with those already seen; for a `page` or
  `sitemap` monitor, scrapes the page and compares a hash of its Markdown. The first call only
  records a baseline. When something is new it returns a `SignedDelivery` (headers and body).
  Hand that to the webhook route, by HTTP POST to `/api/v1/webhooks/<name>` or in process.
  From there on it is handled like any native webhook, including de-duplication: the event id
  is derived from the saved monitor state and what changed, so a poll repeated from the same
  state gives the same id. For a page it also counts the changes already reported, so a page
  that returns to earlier content and then changes the same way again is a new event.

What the mixin does not give you, and a real polling adapter still needs:

- **A schedule.** Something must call `poll_monitor` for each active monitor every
  `schedule_hours`. The design is a `poll_monitors` job put on the queue by a timer
  (EventBridge in production, a loop in the local worker) whose handler walks the active
  `Monitor` rows of that provider. `JobType` in the frozen contracts has no such type today, so
  this needs a contract change.
- **Durable state.** The default `monitor_store` is a dict in memory, lost on restart. Pass a
  mapping backed by a table. `poll_monitor` reads a monitor with `store.get(id)` and saves it
  with `store[id] = monitor`, and the mapping must keep every field of `PolledMonitor`: spec,
  secret, `baseline_taken`, seen URLs, content hash and `changes_reported`. Leave one out and
  it starts again from its default after a restart. Without `changes_reported`, a page that
  repeats an earlier change gets an event id that was already used, and the webhook route
  drops it as a duplicate.
- **Judgement.** The fallback reports every new result for the query. A native semantic
  monitor filters by the instructions; here the investigating agent has to do that, so expect
  more investigations per company. Keep queries narrow.

The fake provider is built on this mixin, so the mixin's paths are covered by the contract
tests and `tests/providers/test_polling_monitors.py`.

## Context.dev notes

- Endpoints used: `POST /v1/news/search`, `POST /v1/search`, `POST /v1/web/scrape`,
  `POST /v1/monitors`, `DELETE /v1/monitors/{id}`. Auth is `Authorization: Bearer <key>`.
- News search filters by publish date on the server (`filterBy.date`, epoch milliseconds,
  inclusive); the adapter still filters again.
- A search monitor runs a web search, not a news search, and by default reports only results
  its judge thinks match the instructions.
- Monitors are created with `webhook.events = ["change.detected"]` and `retry: {}` (the default
  retry schedule). The signing secret comes back once, in `webhook.secret`, and is stored on the
  `Monitor` row.
- Creating a monitor has no idempotency key. If the call fails in a way that leaves the outcome
  unknown (5xx or a timeout after sending), the adapter raises a retryable error instead of
  repeating it. A later sync will create the monitor again, so a failed create can leave an
  unused monitor on the Context.dev side; check the dashboard if a sync reported errors.
- The webhook URL must be public. Monitors created with a `localhost` URL will never deliver.
