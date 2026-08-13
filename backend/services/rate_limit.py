"""In-memory sliding-window rate limiter + per-email login lockout.

Deliberately in-memory (single-process). If NoteVault is ever horizontally
scaled, swap the backing store to Redis without changing the call sites.
"""
import asyncio
import os
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional, Tuple

from fastapi import HTTPException, Request

from deps import logger


@dataclass(frozen=True)
class RateSpec:
    limit: int
    window_seconds: int
    key_prefix: str  # unique per policy so buckets don't collide


class _SlidingWindow:
    """Sliding-window counter. Bucket = deque of monotonic timestamps."""

    def __init__(self) -> None:
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()
        self._last_gc = 0.0
        # `retry_after` cache lets us report a stable wait time to the client.
        self._policy_windows: Dict[str, int] = {}

    async def check(self, spec: RateSpec, key: str) -> Tuple[bool, int]:
        """Return (allowed, retry_after_seconds).

        retry_after_seconds is 0 when allowed, otherwise how long until the
        oldest slot ages out.
        """
        now = time.monotonic()
        full_key = f"{spec.key_prefix}:{key}"
        async with self._lock:
            bucket = self._buckets[full_key]
            cutoff = now - spec.window_seconds
            while bucket and bucket[0] < cutoff:
                bucket.popleft()

            if len(bucket) >= spec.limit:
                # retry-after = time until oldest sample expires
                retry_after = int(spec.window_seconds - (now - bucket[0])) + 1
                return False, max(1, retry_after)

            bucket.append(now)
            self._policy_windows[full_key] = spec.window_seconds

            # Opportunistic GC: sweep empty buckets every 5 min.
            if now - self._last_gc > 300:
                self._last_gc = now
                empty = [k for k, b in self._buckets.items() if not b]
                for k in empty:
                    self._buckets.pop(k, None)
            return True, 0


_rate_state = _SlidingWindow()


def client_ip(request: Request) -> str:
    """Return the real client IP, trusting `TRUSTED_PROXY_HOPS` upstream hops.

    Threat model (R3-01): a naive `xff.split(",")[0]` reads the LEFTMOST entry
    of X-Forwarded-For, which is whatever the caller wrote — completely
    attacker-controlled. Every rate-limit bucket keyed on that value can be
    trivially rotated.

    Correct approach: XFF is APPENDED to by each proxy on the way in, so the
    rightmost entries are the trusted infrastructure. Skip `TRUSTED_PROXY_HOPS`
    of them from the right; the entry immediately to their left is the real
    client (as observed by the OUTERMOST trusted proxy).

    Empirical values for the current preview env (Cloudflare → K8s ingress):
        XFF = "[spoofed?, real_client, cf_edge, k8s_lb]"
        TRUSTED_PROXY_HOPS=2 → parts[-3] = real_client ✓

    If XFF is missing, absurdly short, or `TRUSTED_PROXY_HOPS=0`, fall back to
    `request.client.host`. In K8s that's the ingress-internal IP which
    collapses every client into ONE bucket — a safe over-block, never
    under-block.

    X-Real-IP is deliberately NOT trusted: this preview ingress strips
    spoofed X-Real-IP and does not stamp its own, so it's unreliable.
    """
    hops = _trusted_proxy_hops()
    if hops > 0:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            if len(parts) >= hops + 1:
                return parts[-(hops + 1)]
    return request.client.host if request.client else "unknown"


def _trusted_proxy_hops() -> int:
    raw = os.environ.get("TRUSTED_PROXY_HOPS", "").strip()
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


async def enforce(
    request: Request,
    spec: RateSpec,
    key: str,
) -> None:
    """Raise 429 if the caller has exceeded the policy for `key`."""
    allowed, retry_after = await _rate_state.check(spec, key)
    if not allowed:
        logger.info(
            "rate-limit: %s %s policy=%s key=%s retry_after=%ss",
            request.method,
            request.url.path,
            spec.key_prefix,
            key,
            retry_after,
        )
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please slow down and try again later.",
            headers={"Retry-After": str(retry_after)},
        )


# ---- Policies ----
LOGIN_PER_IP = RateSpec(limit=10, window_seconds=60, key_prefix="login_ip")
REGISTER_PER_IP = RateSpec(limit=5, window_seconds=3600, key_prefix="register_ip")
PUBLIC_SHARE_PER_IP = RateSpec(limit=60, window_seconds=60, key_prefix="pubshare_ip")
AUTHED_PER_USER = RateSpec(limit=120, window_seconds=60, key_prefix="authed_user")


# ---- Per-email login lockout ----
class EmailLoginLockout:
    """Rolling failed-login counter keyed by email. Reset on success."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 900) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    def _prune(self, now: float, bucket: Deque[float]) -> None:
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

    async def check_locked(self, email: str) -> Optional[int]:
        """If the email is currently locked, return retry-after seconds; else None."""
        now = time.monotonic()
        async with self._lock:
            bucket = self._buckets.get(email)
            if not bucket:
                return None
            self._prune(now, bucket)
            if len(bucket) >= self.max_failures:
                retry_after = int(self.window_seconds - (now - bucket[0])) + 1
                return max(1, retry_after)
            return None

    async def record_failure(self, email: str) -> None:
        now = time.monotonic()
        async with self._lock:
            bucket = self._buckets[email]
            self._prune(now, bucket)
            bucket.append(now)

    async def reset(self, email: str) -> None:
        async with self._lock:
            self._buckets.pop(email, None)


email_lockout = EmailLoginLockout(max_failures=5, window_seconds=900)
