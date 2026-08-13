"""NoteVault backend — Phase 4 + V2 audit hardened.

Auth + Folders/Notes + Tags/Search + Public Share Links. All routes prefixed
`/api`. JWT is HS256 with `jti` + `tv` (token_version) claims for revocation
and logout-all. Startup: indexes (incl. token_denylist TTL), demo seed +
demo data wipe, one-time title sanitisation sweep (DEEP-01), hourly purge.
"""
import asyncio
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from deps import (
    DB_NAME,
    ROOT_DIR,
    SCHEME_BCRYPT_SHA256,
    db,
    hash_password,
    logger,
    mongo_client,
    utcnow_iso,
    verify_password,
)
from routes.auth import router as auth_router
from routes.folders import router as folders_router
from routes.notes import router as notes_router
from routes.search import router as search_router
from routes.shares import (
    notes_shares_router,
    public_share_router,
    share_router,
)
from routes.tags import router as tags_router
from routes.trash import router as trash_router
from services.config import allowed_origins, is_debug_enabled
from services.errors import CodedHTTPException, coded_exception_handler
from services.middleware import (
    OriginEnforcementMiddleware,
    SecurityHeadersMiddleware,
    SmartCORSMiddleware,
)
from services.rate_limit import AUTHED_PER_USER, enforce
from services.sanitize import strip_html

# ---- App: docs gated behind NOTEVAULT_DEBUG (openapi.json stays public) ----
# BUG-04/12: OpenAPI schema stays reachable so testers and API clients can
# always introspect the surface. Only the interactive Swagger/ReDoc UIs are
# hidden when debug is off.
_DEBUG = is_debug_enabled()
app = FastAPI(
    title="NoteVault API",
    version="0.4.0",
    openapi_url="/api/openapi.json",
    docs_url="/api/docs" if _DEBUG else None,
    redoc_url="/api/redoc" if _DEBUG else None,
)

# Middleware order matters: outermost added last. Reverse order of execution:
#   Request  → SmartCORSMiddleware → OriginEnforcementMiddleware
#            → SecurityHeadersMiddleware → route
#   Response ← SecurityHeadersMiddleware ← OriginEnforcementMiddleware
#            ← SmartCORSMiddleware ← route
# We want CORS response headers on EVERY response including origin-blocked
# ones, so SmartCORSMiddleware is added last (runs outermost). Security
# headers wrap the inner stack.
app.add_middleware(SmartCORSMiddleware)
app.add_middleware(OriginEnforcementMiddleware)
app.add_middleware(SecurityHeadersMiddleware)


# ---- Per-user rate limit for the authenticated API surface ----
_AUTHED_EXEMPT_PATH_PREFIXES = (
    "/api/auth/",       # own rate limits + email lockout
    "/api/public/",     # own per-IP limit + unauth
    "/api/health",
    "/api/openapi",
    "/api/docs",
    "/api/redoc",
)


@app.middleware("http")
async def _authed_rate_limit(request: Request, call_next):
    """Cheap per-user cap on the authenticated API surface (120/min/user).

    Only fires for /api/* paths that carry a Bearer token, and skips the
    endpoints that have their own tailored policy (auth, public share).
    """
    path = request.url.path
    if not path.startswith("/api/") or any(
        path.startswith(p) for p in _AUTHED_EXEMPT_PATH_PREFIXES
    ):
        return await call_next(request)

    auth_header = request.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        return await call_next(request)

    # Bucket by a SHA-256 prefix of the token. Avoids assumptions about JWT
    # structure and future-proofs against alternative token formats. Distinct
    # tokens → distinct bucket keys.
    import hashlib
    bucket_key = hashlib.sha256(auth_header[7:].strip().encode("utf-8")).hexdigest()[:32]
    try:
        await enforce(request, AUTHED_PER_USER, bucket_key)
    except HTTPException as e:
        return JSONResponse(
            status_code=e.status_code,
            content={"detail": e.detail},
            headers=e.headers or {},
        )
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def _validation_exception_handler(request: Request, exc: RequestValidationError):
    """Return 400 for all /api/* body validation errors with a friendly detail string.

    Special case: Pydantic type errors on a `tags` field of the note routes are
    remapped to `INVALID_TAG` to preserve the pre-existing coded-error contract
    (see services/tags.process_tags).
    """
    raw_errors = exc.errors()
    safe_errors = []
    for e in raw_errors:
        safe = {k: v for k, v in e.items() if k != "ctx"}
        ctx = e.get("ctx")
        if isinstance(ctx, dict):
            safe["ctx"] = {ck: (str(cv) if isinstance(cv, Exception) else cv) for ck, cv in ctx.items()}
        # `input` may be non-serializable in edge cases; coerce to str for safety.
        if "input" in safe and not isinstance(safe["input"], (str, int, float, bool, type(None), list, dict)):
            safe["input"] = str(safe["input"])
        safe_errors.append(safe)

    # Note-routes: remap tag-element type errors to INVALID_TAG.
    if request.url.path.startswith("/api/notes"):
        for e in safe_errors:
            loc = e.get("loc", []) or []
            if "tags" in loc:
                bad_input = e.get("input")
                return JSONResponse(
                    status_code=400,
                    content={
                        "detail": f"Invalid tag {bad_input!r}: tags must be strings.",
                        "code": "INVALID_TAG",
                        "errors": safe_errors,
                    },
                )

    if request.url.path.startswith("/api/"):
        first_msg = "Invalid request."
        for e in safe_errors:
            msg = e.get("msg")
            if msg:
                first_msg = msg[len("Value error, "):] if msg.startswith("Value error, ") else msg
                break
        return JSONResponse(status_code=400, content={"detail": first_msg, "errors": safe_errors})
    return JSONResponse(status_code=422, content={"detail": safe_errors})


app.add_exception_handler(CodedHTTPException, coded_exception_handler)


# ---- health + routers ----
@app.get("/api/health")
async def health():
    return {"status": "ok"}




app.include_router(auth_router)
app.include_router(folders_router)
app.include_router(notes_router)
app.include_router(tags_router)
app.include_router(search_router)
app.include_router(trash_router)
app.include_router(notes_shares_router)
app.include_router(share_router)
app.include_router(public_share_router)


# ---- startup: indexes, demo seed + wipe, purge task ----
DEMO_EMAIL = "demo@notevault.app"
DEMO_PASSWORD = "Demo1234!"
DEMO_NAME = "Demo User"

_purge_task: asyncio.Task | None = None


async def _ensure_indexes() -> None:
    await db.users.create_index("email", unique=True)
    await db.folders.create_index([("user_id", 1), ("parent_id", 1)])
    await db.folders.create_index([("user_id", 1), ("deleted_at", 1)])
    await db.notes.create_index([("user_id", 1), ("folder_id", 1), ("deleted_at", 1)])
    await db.notes.create_index([("user_id", 1), ("updated_at", -1)])
    await db.notes.create_index([("user_id", 1), ("deleted_at", 1)])
    await db.notes.create_index([("user_id", 1), ("tags", 1)])
    await db.share_links.create_index("token_hash", unique=True)
    await db.share_links.create_index([("note_id", 1), ("revoked_at", 1)])
    await db.share_links.create_index([("user_id", 1), ("note_id", 1)])
    await db.token_denylist.create_index("jti", unique=True)
    await db.token_denylist.create_index("expires_at", expireAfterSeconds=0)
    try:
        await db.notes.create_index(
            [("title", "text"), ("tags", "text"), ("body", "text")],
            weights={"title": 10, "tags": 5, "body": 1},
            name="notes_text",
            default_language="english",
        )
    except Exception as e:
        logger.warning("Could not create text index (may exist with different spec): %s", e)
    logger.info("Indexes ensured on users/folders/notes/share_links/token_denylist")


async def _ensure_user_defaults() -> None:
    """One-shot migration for users missing V2 fields.

    - `token_version` defaults to 0 for legacy users so BUG-13 semantics work
      immediately for anyone who's already registered.
    """
    result = await db.users.update_many(
        {"token_version": {"$exists": False}},
        {"$set": {"token_version": 0}},
    )
    if result.modified_count:
        logger.info("Backfilled token_version=0 on %d users", result.modified_count)


async def _sanitize_existing_titles() -> None:
    """One-time sweep to strip HTML from any pre-existing note titles.

    DEEP-01: titles predating the V2 fix may already contain payloads like
    `<script>alert(1)</script>`. This job scans every note whose title looks
    like it might contain HTML (fast substring check on `<`) and rewrites it
    through the same `strip_html` used at ingress.
    """
    candidates = db.notes.find(
        {"title": {"$regex": "<"}}, {"_id": 1, "title": 1}
    )
    fixed = 0
    async for doc in candidates:
        cleaned = strip_html(doc.get("title") or "").strip() or "Untitled"
        if cleaned != doc.get("title"):
            await db.notes.update_one({"_id": doc["_id"]}, {"$set": {"title": cleaned}})
            fixed += 1
    if fixed:
        logger.info("Sanitized HTML out of %d existing note titles (DEEP-01)", fixed)


async def _seed_demo() -> None:
    """Create OR reset the demo account. BUG-08: wipe all demo-owned data on
    every startup so an untrusted visitor never inherits someone else's notes,
    folders, shares, or trash.
    """
    existing = await db.users.find_one({"email": DEMO_EMAIL})
    if existing is None:
        await db.users.insert_one({
            "email": DEMO_EMAIL,
            "password_hash": hash_password(DEMO_PASSWORD),
            "password_scheme": SCHEME_BCRYPT_SHA256,
            "display_name": DEMO_NAME,
            "is_demo": True,
            "token_version": 0,
            "created_at": utcnow_iso(),
        })
        logger.info("Demo seed created: %s", DEMO_EMAIL)
        return

    # Ensure password + scheme are current.
    updates: dict = {}
    if not verify_password(
        DEMO_PASSWORD,
        existing.get("password_hash", ""),
        existing.get("password_scheme"),
    ):
        updates["password_hash"] = hash_password(DEMO_PASSWORD)
        updates["password_scheme"] = SCHEME_BCRYPT_SHA256
    if not existing.get("is_demo"):
        updates["is_demo"] = True
    if "token_version" not in existing:
        updates["token_version"] = 0
    if updates:
        await db.users.update_one({"_id": existing["_id"]}, {"$set": updates})
        logger.info("Demo seed re-synced fields: %s", ",".join(updates.keys()))

    # BUG-08: wipe demo-owned data + tokens so no cross-visitor leakage.
    demo_id = existing["_id"]
    notes_del = await db.notes.delete_many({"user_id": demo_id})
    folders_del = await db.folders.delete_many({"user_id": demo_id})
    shares_del = await db.share_links.delete_many({"user_id": demo_id})
    denylist_del = await db.token_denylist.delete_many({"user_id": demo_id})
    logger.info(
        "Demo data wiped: %d notes, %d folders, %d share_links, %d revoked tokens",
        notes_del.deleted_count,
        folders_del.deleted_count,
        shares_del.deleted_count,
        denylist_del.deleted_count,
    )


async def _purge_expired() -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    # First, collect the note IDs that will be hard-deleted so we can cascade shares.
    stale_notes = await db.notes.find(
        {"deleted_at": {"$ne": None, "$lt": cutoff}}, {"_id": 1}
    ).to_list(length=100000)
    stale_ids = [d["_id"] for d in stale_notes]
    s = 0
    if stale_ids:
        share_res = await db.share_links.delete_many({"note_id": {"$in": stale_ids}})
        s = share_res.deleted_count
    n = await db.notes.delete_many({"deleted_at": {"$ne": None, "$lt": cutoff}})
    f = await db.folders.delete_many({"deleted_at": {"$ne": None, "$lt": cutoff}})
    if n.deleted_count or f.deleted_count or s:
        logger.info(
            "Auto-purge: removed %d notes, %d folders, %d share_links older than 30 days",
            n.deleted_count,
            f.deleted_count,
            s,
        )


async def _purge_loop() -> None:
    while True:
        try:
            await _purge_expired()
        except Exception:
            logger.exception("Auto-purge iteration failed")
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            break


@app.on_event("startup")
async def _startup() -> None:
    origins = allowed_origins()
    logger.info(
        "NoteVault starting: database=%s debug=%s cors_origins=%s",
        DB_NAME,
        _DEBUG,
        origins if origins else "<none — all cross-origin browser calls will be rejected>",
    )
    await _ensure_indexes()
    await _ensure_user_defaults()
    await _sanitize_existing_titles()
    await _seed_demo()
    # Run one purge now, then schedule hourly.
    try:
        await _purge_expired()
    except Exception:
        logger.exception("Initial purge failed")
    global _purge_task
    _purge_task = asyncio.create_task(_purge_loop())


@app.on_event("shutdown")
async def _shutdown() -> None:
    if _purge_task and not _purge_task.done():
        _purge_task.cancel()
    mongo_client.close()
