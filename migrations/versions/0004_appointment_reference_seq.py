"""appointment reference sequence

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-07

The single Postgres sequence behind the ``APT-NNNN`` booking reference (S-010).
``nextval`` is non-transactional, so a rolled-back booking still consumes a number and
references may gap — uniqueness is what matters (plan issue-46). The sequence is
platform infrastructure, not a canonical entity, so it has no entry in
``app/repository/tables.py``.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(sa.schema.CreateSequence(sa.Sequence("appointment_reference_seq")))


def downgrade() -> None:
    op.execute(sa.schema.DropSequence(sa.Sequence("appointment_reference_seq")))
