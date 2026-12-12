"""Cloudflare Turnstile siteverify client (S-012, NFR-9).

``verify_token`` asks Cloudflare to check a Turnstile token (the P3 ``response``) against the
site's server-side ``secret``. It returns ``True`` only for an HTTP 200 whose JSON body has
``success == true``. Every other outcome — a ``success: false`` body, a non-200 status, a
malformed or missing-``success`` body, or a transport error — fails closed as ``False``: when a
secret is configured, a verification that cannot be trusted blocks the booking rather than
letting it through.

Only integrations imports ``httpx`` (P-ADR-006 rule 4). The ``client`` argument is injectable so
tests fake the wire with ``httpx.MockTransport`` and no real secret or network is touched (NFR-9).
"""

import httpx

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def verify_token(*, token: str, secret: str, client: httpx.Client | None = None) -> bool:
    """Return ``True`` when Cloudflare confirms ``token`` against ``secret``; else ``False``."""
    owns_client = client is None
    if owns_client:
        client = httpx.Client()
    try:
        try:
            response = client.post(
                TURNSTILE_VERIFY_URL,
                data={"secret": secret, "response": token},
            )
        except httpx.RequestError:
            return False

        if response.status_code != 200:
            return False

        try:
            body = response.json()
        except ValueError:
            return False

        if not isinstance(body, dict):
            return False
        return body.get("success") is True
    finally:
        if owns_client:
            client.close()
