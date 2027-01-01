"""Fire a fake change webhook at a running local API, to demo the flow offline.

    uv run python -m offerkavach.monitoring.simulate "Zentrix Labs"

Needs WEB_PROVIDER=fake and monitors already synced for the company. It signs the delivery with
the monitor's stored secret and POSTs it to the webhook route, exactly as a provider would.
"""

from __future__ import annotations

import argparse
import sys

import httpx
from sqlalchemy import select

from offerkavach.config import get_settings
from offerkavach.db.models import Company, Monitor
from offerkavach.db.session import session_scope
from offerkavach.providers.fake import FakeProvider


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("company", help="company name as uploaded")
    parser.add_argument("--summary", default="New coverage found for this company")
    parser.add_argument("--url", default=None, help="page the change points at")
    parser.add_argument("--api", default=get_settings().public_api_base_url)
    args = parser.parse_args(argv)

    fake = FakeProvider()
    with session_scope() as db:
        monitor = db.scalars(
            select(Monitor)
            .join(Company, Company.id == Monitor.company_id)
            .where(
                Company.name_key == " ".join(args.company.lower().split()),
                Monitor.provider == fake.name,
                Monitor.active.is_(True),
            )
            .order_by(Monitor.kind.desc())  # the search monitor first
        ).first()
        if monitor is None:
            print(f"No active fake monitor for {args.company!r}. Upload offers and sync first.")
            return 1
        delivery = fake.emit_change(
            monitor.external_id, args.summary, url=args.url, secret=monitor.webhook_secret
        )
    response = httpx.post(
        f"{args.api.rstrip('/')}/api/v1/webhooks/{fake.name}",
        content=delivery.body,
        headers=delivery.headers,
        timeout=10,
    )
    print(response.status_code, response.text)
    return 0 if response.is_success else 1


if __name__ == "__main__":
    sys.exit(main())
