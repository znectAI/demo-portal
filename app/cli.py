"""create-owner command (S-007, S4): one-off provisioning of the first owner.

Run as ``python -m app.cli create-owner --email <email>``. ``main`` prompts for the
password without echoing it, then delegates to ``create_owner_cmd``, which provisions
the account through the owner-auth service and prints the otpauth URI, the TOTP secret
and a scannable QR code exactly once. A password under 12 characters or an existing
account exits nonzero with a message.

Like ``app.main``, this is a composition root: it imports only config, the service
layer and ``segno`` (the QR renderer named in the X3 binding) — it never reaches into
the repository or the database libraries itself.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from getpass import getpass
from typing import TextIO

import segno

from app.config import Settings
from app.service import owner_auth


def create_owner_cmd(
    email: str, password: str, database_url: str, encryption_key: str, out: TextIO
) -> int:
    """Create the first owner account and print its authenticator setup once.

    Returns ``0`` on success. Returns nonzero when the password is under 12 characters
    or an owner account already exists, printing the reason to ``out``. The TOTP secret
    is encrypted at rest under ``encryption_key`` (X5 / P-ADR-009 point 3).
    """
    try:
        creation = owner_auth.create_owner(
            database_url, email, password, encryption_key, datetime.now(UTC)
        )
    except owner_auth.PasswordTooShort as exc:
        print(f"error: {exc}", file=out)
        return 1
    except owner_auth.OwnerAlreadyExists:
        print("error: an owner account already exists", file=out)
        return 1

    print("Scan this QR code with your authenticator app:", file=out)
    segno.make(creation.provisioning_uri).terminal(out=out)
    print(f"Secret: {creation.totp_secret}", file=out)
    print(f"Provisioning URI: {creation.provisioning_uri}", file=out)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Prompt for the owner password and run the requested command."""
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)
    create_parser = subparsers.add_parser("create-owner", help="provision the first owner account")
    create_parser.add_argument("--email", required=True, help="the owner's email address")

    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if args.command != "create-owner":
        parser.error(f"unknown command: {args.command}")

    password = getpass("Owner password: ")
    settings = Settings()
    return create_owner_cmd(
        args.email,
        password,
        settings.database_url,
        settings.encryption_key.get_secret_value(),
        sys.stdout,
    )


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
