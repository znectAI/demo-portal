"""booked appointments must not overlap

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-10

INV-1 (R-RULE-3 / R-RULE-5): a slot holds exactly one appointment. The 0001 partial
unique index blocks only a duplicate *start* time, so two customers with already-loaded
slot lists could still book 10:00 and 10:30 when the slot length is 45 or 60 minutes.
This exclusion constraint on ``tstzrange(start_time, end_time)`` rejects any overlap
between Booked rows (back-to-back slots are fine: the default half-open range is
``[start, end)``), including two concurrent confirms — the second commit violates the
constraint. ``tstzrange``'s ``&&`` overlap check is part of the built-in range GiST
operator class, so no extension is required.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            ALTER TABLE appointments
            ADD CONSTRAINT ex_appointments_no_booked_overlap
            EXCLUDE USING gist (tstzrange(start_time, end_time) WITH &&)
            WHERE (status = 'Booked')
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text("ALTER TABLE appointments DROP CONSTRAINT ex_appointments_no_booked_overlap")
    )
