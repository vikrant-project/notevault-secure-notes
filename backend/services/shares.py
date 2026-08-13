"""Share-link helpers: token gen, hashing, status, expiry composition."""
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from services.errors import CodedHTTPException

ExpiresIn = Literal["24h", "7d", "30d", "never"]
EXPIRES_IN_ALLOWED = ("24h", "7d", "30d", "never")


def generate_token() -> str:
    """Cryptographically-strong URL-safe token (~43 chars)."""
    return secrets.token_urlsafe(32)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_expires_at(spec: str, now: datetime) -> Optional[str]:
    """Convert an `expires_in` string to an ISO-8601 UTC timestamp (or None for 'never')."""
    if spec == "never":
        return None
    if spec == "24h":
        return (now + timedelta(hours=24)).isoformat()
    if spec == "7d":
        return (now + timedelta(days=7)).isoformat()
    if spec == "30d":
        return (now + timedelta(days=30)).isoformat()
    raise CodedHTTPException(
        400,
        f"Invalid expires_in value. Allowed: {EXPIRES_IN_ALLOWED}.",
        "INVALID_EXPIRY",
    )


def compute_status(share: dict, now_iso: str) -> str:
    """Return one of 'active' | 'expired' | 'revoked'."""
    if share.get("revoked_at"):
        return "revoked"
    exp = share.get("expires_at")
    if exp and exp < now_iso:
        return "expired"
    return "active"


def public_origin(request, env_url: Optional[str]) -> str:
    """Compose the origin used for the public /s/<token> URL.

    Precedence: `PUBLIC_APP_URL` env var → forwarded Host header → request.base_url.
    """
    if env_url:
        return env_url.rstrip("/")
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    if host:
        proto = request.headers.get("x-forwarded-proto", "https")
        return f"{proto}://{host}"
    base = str(request.base_url).rstrip("/")
    return base
