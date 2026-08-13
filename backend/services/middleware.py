"""HTTP middlewares: CORS, security headers, request-Origin enforcement.

## Why we can't just check `Origin` in this environment

The Kubernetes/Cloudflare ingress in front of this app performs TWO
transformations we can't disable from within `/app/backend`:

1.  On the RESPONSE side, it injects `Access-Control-Allow-Origin: *`
    over whatever the app emits.
2.  On the REQUEST side, it REWRITES the browser's `Origin: <original>`
    header to the internal cluster hostname
    (`https://note-auth-demo.cluster-12.preview.emergentcf.cloud`) before
    handing the request to the app.

Consequence: at the app layer, both the legitimate frontend
(`note-auth-demo.preview.emergentagent.com`) AND an attacker page
(`evil-attacker.com`) appear to originate from the same rewritten cluster
hostname. `Origin`-based allowlisting cannot distinguish them.

## What we use instead: Fetch Metadata Request Headers (`Sec-Fetch-*`)

Modern browsers stamp `Sec-Fetch-Site`, `Sec-Fetch-Mode`, and
`Sec-Fetch-Dest` on every outbound fetch. They are on the Fetch spec's
forbidden-header list — JavaScript cannot set or override them. The K8s
ingress does NOT touch them (verified empirically by logging every header
delivered to the app for cross-origin curl POSTs).

The middleware trusts `Sec-Fetch-Site`:

- `same-origin` / `same-site` / `none` → allow
- `cross-site` / `cross-origin` → BLOCK when state-changing (POST/PATCH/
  PUT/DELETE) OR credentialed (Authorization: Bearer)

For older browsers / non-browser clients that omit `Sec-Fetch-*`, we
fall back to the Origin-allowlist check (`services.config.is_origin_allowed`,
which honors glob patterns for the rewritten cluster hostname). If neither
signal is present, the request is treated as server-to-server and allowed.

See BUG-03 V2 in `/app/report/security_audit.md` for the full rationale
and the reproducing curls that led to this design.
"""
from typing import Callable

from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from services.config import is_origin_allowed


_PUBLIC_PATH_PREFIX = "/api/public/"
_ALLOWED_METHODS = "GET, POST, PATCH, DELETE, OPTIONS"
_ALLOWED_HEADERS = "Authorization, Content-Type, Accept, X-Requested-With"
_STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Sec-Fetch-Site values that mean "not coming from a different site". These are
# safe to allow. `cross-site` (and its stricter cousin `cross-origin`, which no
# browser currently uses but is spec-reserved) are the only values we block.
_SEC_FETCH_SAFE = {"same-origin", "same-site", "none"}


class SmartCORSMiddleware(BaseHTTPMiddleware):
    """Origin-allowlisted response CORS with a public-share carve-out.

    NOTE: The K8s ingress in this preview deploy overrides these outbound
    headers with `Access-Control-Allow-Origin: *`. `OriginEnforcementMiddleware`
    is the real access-control gate; this middleware exists so the app remains
    correct in deployments without such an ingress.
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        origin = request.headers.get("origin")
        is_public = request.url.path.startswith(_PUBLIC_PATH_PREFIX)

        if request.method == "OPTIONS":
            response = Response(status_code=204)
            self._apply_cors(response, origin, is_public, preflight=True)
            return response

        response = await call_next(request)
        self._apply_cors(response, origin, is_public, preflight=False)
        return response

    @staticmethod
    def _apply_cors(
        response: Response, origin: str | None, is_public: bool, preflight: bool
    ) -> None:
        if is_public:
            response.headers["Access-Control-Allow-Origin"] = "*"
            response.headers["Access-Control-Allow-Credentials"] = "false"
            response.headers["Vary"] = "Origin"
        else:
            if origin and is_origin_allowed(origin):
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Access-Control-Allow-Credentials"] = "true"
                response.headers["Vary"] = "Origin"
        if preflight:
            response.headers["Access-Control-Allow-Methods"] = _ALLOWED_METHODS
            response.headers["Access-Control-Allow-Headers"] = _ALLOWED_HEADERS
            response.headers["Access-Control-Max-Age"] = "600"


class OriginEnforcementMiddleware(BaseHTTPMiddleware):
    """App-layer defense against cross-site requests.

    Primary signal: `Sec-Fetch-Site` (Fetch Metadata Request Header). This is
    stamped by the browser, cannot be forged by JavaScript, and is NOT
    rewritten by the ingress. When `Sec-Fetch-Site: cross-site` is present on
    a state-changing OR credentialed request, we reject with 403
    `ORIGIN_BLOCKED`.

    Fallback rule: `Sec-Fetch-Site` absent →
      - if `Origin` IS present → 403 ORIGIN_BLOCKED (either an ancient browser
        without Fetch Metadata support, or a non-browser client with no
        legitimate reason to set Origin — both risky in this env because the
        ingress rewrites Origin to the internal cluster hostname).
      - if `Origin` is also absent → allow (server-to-server, curl default,
        webhook, cron).

    Never blocked:
      - Requests with neither `Origin` nor `Sec-Fetch-Site` (server-to-server,
        curl default, webhook, cron).
      - Public share endpoints (`/api/public/*`) and health probes.
      - Same-origin/same-site requests reported by the browser itself.
      - Unauthenticated safe reads (GET/HEAD without Authorization).
    """

    _EXEMPT_PATHS = ("/api/public/", "/api/health", "/api/openapi.json")

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path

        # OPTIONS preflight is handled by SmartCORSMiddleware which runs
        # after us in the stack.
        if request.method == "OPTIONS":
            return await call_next(request)

        # Exempt paths: public share endpoints, health, and the schema.
        if any(path.startswith(p) for p in self._EXEMPT_PATHS):
            return await call_next(request)

        method_upper = request.method.upper()
        is_state_change = method_upper in _STATE_CHANGING_METHODS
        has_bearer = "authorization" in {k.lower() for k in request.headers.keys()}
        needs_gate = is_state_change or has_bearer
        if not needs_gate:
            # Unauth safe reads: nothing sensitive to protect.
            return await call_next(request)

        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        origin = request.headers.get("origin")

        # ---- Primary check: Sec-Fetch-Site ----
        if sec_fetch_site:
            if sec_fetch_site in _SEC_FETCH_SAFE:
                return await call_next(request)
            # Anything else (`cross-site`, `cross-origin`, unrecognised) → block.
            return self._blocked()

        # ---- Sec-Fetch-Site absent ----
        # V3 (R3-repeat): the previous fallback trusted the Origin allowlist
        # when Sec-Fetch-Site was missing. In this environment the K8s ingress
        # rewrites Origin to the internal cluster hostname, which matches the
        # wildcard — so an attacker's curl with `Origin: https://evil.com` and
        # a stolen Bearer sailed through as `201`.
        #
        # New rule: if Origin IS present but Sec-Fetch-Site is NOT, this is
        # either an ancient browser (extremely rare, security-risky) or a
        # non-browser client that has no legitimate reason to set Origin.
        # Reject.
        if origin is not None:
            return self._blocked()

        # No Origin AND no Sec-Fetch-Site → server-to-server / curl default.
        # There is no signal that this is a cross-site attack; allow.
        return await call_next(request)

    @staticmethod
    def _blocked() -> Response:
        return JSONResponse(
            status_code=403,
            content={
                "detail": "Cross-origin request from disallowed origin.",
                "code": "ORIGIN_BLOCKED",
            },
        )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach common security headers to every response."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        path = request.url.path
        docs_paths = ("/api/docs", "/api/redoc", "/api/openapi.json")
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        h.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=(), payment=()")
        h.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        h.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        if any(path.startswith(p) for p in docs_paths):
            h.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "img-src 'self' data: https://fastapi.tiangolo.com; "
                "font-src 'self' data:; "
                "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            )
        else:
            h.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            )
        return response
