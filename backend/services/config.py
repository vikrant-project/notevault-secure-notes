"""Runtime config helpers.

Centralizes reads of env flags so route/middleware code doesn't inline the
truthy-string parsing (empty and "0" both mean off).
"""
import fnmatch
import os
from functools import lru_cache
from typing import List


def is_debug_enabled() -> bool:
    """True iff NOTEVAULT_DEBUG env var is set to a truthy value.

    Truthy: "1", "true", "yes", "on" (case-insensitive).
    Everything else — including empty and "0" — is off.
    """
    raw = os.environ.get("NOTEVAULT_DEBUG", "")
    return raw.strip().lower() in ("1", "true", "yes", "on")


@lru_cache(maxsize=1)
def allowed_origins() -> List[str]:
    """Return the parsed allowlist from ALLOWED_ORIGINS env.

    Comma-separated. Entries may include glob wildcards (e.g.
    `https://*.preview.emergentagent.com`) — this is required because the
    Kubernetes ingress in the preview environment rewrites the browser's
    `Origin` header to an internal cluster hostname the app has no visibility
    into. Wildcard matching is done via `fnmatch` in `is_origin_allowed`.

    Falls back to PUBLIC_APP_URL if unset.
    """
    raw = os.environ.get("ALLOWED_ORIGINS", "").strip()
    if not raw:
        fallback = os.environ.get("PUBLIC_APP_URL", "").strip()
        return [fallback.rstrip("/")] if fallback else []
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


def is_origin_allowed(origin: str) -> bool:
    """True if `origin` matches any entry in the allowlist.

    Entries may use `*` glob wildcards (fnmatch semantics). Trailing slashes
    are normalized. Case-sensitive host comparison (browsers always lower-case
    the host part; wildcards must lower-case too if used).
    """
    if not origin:
        return False
    normalized = origin.rstrip("/")
    for pattern in allowed_origins():
        if "*" in pattern or "?" in pattern:
            if fnmatch.fnmatchcase(normalized, pattern):
                return True
        elif normalized == pattern:
            return True
    return False
