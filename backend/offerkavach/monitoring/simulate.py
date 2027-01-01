"""Fire a fake change webhook at a running local API, to demo the flow offline.

    uv run python -m offerkavach.monitoring.simulate "Zentrix Labs"
    uv run python -m offerkavach.monitoring.simulate "Zentrix Labs" --college "Test College"

`--college` is needed only when more than one college has a company with that name.

Needs WEB_PROVIDER=fake and monitors already synced for the company. It signs the delivery with
the monitor's stored secret and POSTs it to the webhook route, exactly as a provider would.
"""

from __future__ import annotations

import argparse
import sys

import httpx
from sqlalchemy import select

from offerkavach.config import get_settings
from offerkavach.db.models import College, Company, Monitor, text_key
from offerkavach.db.session import session_scope
from offerkavach.providers.fake import FakeProvider


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("company", help="company name as uploaded")
    parser.add_argument(
        "--college", default=None, help="college name, if the company is in several"
    )
    parser.add_argument("--summary", default="New coverage found for this company")
    parser.add_argument("--url", default=None, help="page the change points at")
    parser.add_argument("--api", default=get_settings().public_api_base_url)
    args = parser.parse_args(argv)

    fake = FakeProvider()
    with session_scope() as db:
        query = (
            select(Monitor, College.name)
            .join(Company, Company.id == Monitor.company_id)
            .join(College, College.id == Company.college_id)
            .where(
                Company.name_key == text_key(args.company),
                Monitor.provider == fake.name,
                Monitor.active.is_(True),
            )
            .order_by(Monitor.kind.desc())  # the search monitor first
        )
        if args.college is not None:
            query = query.where(College.name_key == text_key(args.college))
        found = db.execute(query).all()
        if not found:
            where = f" at {args.college!r}" if args.college is not None else ""
            print(
                f"No active fake monitor for {args.company!r}{where}. Upload offers and sync first."
            )
            return 1
        colleges = sorted({college for _, college in found})
        if len(colleges) > 1:
            names = ", ".join(repr(name) for name in colleges)
            print(
                f"{args.company!r} is a company at more than one college: {names}. "
                "Say which one with --college."
            )
            return 2
        monitor = found[0][0]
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
