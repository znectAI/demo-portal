"""Field-level encryption for secrets stored in the database (X5 / P-ADR-009).

TOTP secrets are stored encrypted at rest, never in plaintext (P-ADR-009 point 3);
later stories use the same helper for the Google OAuth refresh token. The Fernet key
comes from the secret store (the ``Settings.encryption_key`` field, X5), never from
the database, never committed and never logged. Only the service uses this helper:
the repository round-trips the opaque token unchanged, and the canonical
``OwnerAccount.totp_secret`` field holds the encrypted value once persisted.
"""

from cryptography.fernet import Fernet, InvalidToken


def encrypt_secret(key: str, plaintext: str) -> str:
    """Return a Fernet token for ``plaintext`` under ``key``."""
    return Fernet(key).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(key: str, token: str) -> str:
    """Return the plaintext of a Fernet ``token`` under ``key``.

    Raises ``ValueError`` when the token cannot be decrypted (a wrong or rotated
    key, or a corrupted value). The caller treats that as an internal error, not a
    wrong credential, so the plaintext and the key are never leaked into a message.
    """
    try:
        return Fernet(key).decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("secret cannot be decrypted with the configured key") from exc
