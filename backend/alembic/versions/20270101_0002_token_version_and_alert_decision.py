"""officer token version and the decision recorded on an alert

Revision ID: 0002
Revises: 0001
Create Date: 2027-01-01 18:00:00.000000

`officers.token_version` lets a password change end the tokens issued before it. Existing
officers start at 0, which is also what a token without a version claim counts as, so nobody
is signed out by this migration.

`alerts.decision` records which decision an officer made, so a repeat of the same decision can
be queued again while a different one is refused.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("officers", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("token_version", sa.Integer(), server_default="0", nullable=False)
        )
    with op.batch_alter_table("alerts", schema=None) as batch_op:
        batch_op.add_column(sa.Column("decision", sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column("decision_token", sa.String(length=32), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("alerts", schema=None) as batch_op:
        batch_op.drop_column("decision_token")
        batch_op.drop_column("decision")
    with op.batch_alter_table("officers", schema=None) as batch_op:
        batch_op.drop_column("token_version")
