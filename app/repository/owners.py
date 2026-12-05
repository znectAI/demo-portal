"""Owner-account row access (S-007, X3): load, insert and login-failure update.

These functions take the service's open ``conn`` (from ``db.transaction``) and write
into the caller's transaction, so a login's account mutation and its audit row commit
or vanish together. Only the repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.canonical.models import OwnerAccount
from app.repository import tables
from app.repository.mappers import owner_account_from_row


def load_account(conn: Connection, email: str) -> OwnerAccount | None:
    """Return the account for ``email``, or ``None`` when none exists."""
    stmt = sa.select(tables.owner_account).where(tables.owner_account.c.email == email)
    row = conn.execute(stmt).mappings().first()
    return None if row is None else owner_account_from_row(row)


def load_any_account(conn: Connection) -> OwnerAccount | None:
    """Return any owner account, or ``None`` when the portal has none yet.

    The portal has a single owner (R-ROLE-1), so ``create_owner`` uses this to
    refuse a second account regardless of the attempted email.
    """
    row = conn.execute(sa.select(tables.owner_account).limit(1)).mappings().first()
    return None if row is None else owner_account_from_row(row)


def insert_account(conn: Connection, account: OwnerAccount) -> None:
    """Insert one owner account into the caller's open transaction."""
    conn.execute(
        sa.insert(tables.owner_account).values(
            email=account.email,
            password_hash=account.password_hash,
            totp_secret=account.totp_secret,
            failed_login_count=account.failed_login_count,
            locked_until=account.locked_until,
        )
    )


def update_login_failure(
    conn: Connection,
    email: str,
    *,
    failed_login_count: int,
    locked_until: datetime | None,
) -> None:
    """Set the failure count and (possibly cleared) lock deadline for ``email``."""
    conn.execute(
        sa.update(tables.owner_account)
        .where(tables.owner_account.c.email == email)
        .values(failed_login_count=failed_login_count, locked_until=locked_until)
    )
