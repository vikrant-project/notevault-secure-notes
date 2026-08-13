"""Auth endpoints — hardened for the Phase 4 + V2 security audits.

V1 hardening (still in place):
  - Per-IP rate limits (login 10/min, register 5/hour)
  - Bcrypt SHA-256 pre-hash + 128-char length cap
  - Uniform 400 on register (no email enumeration)
  - JWT revocation via /logout + token_denylist

V2 hardening (this file):
  - NEW-01: password verified FIRST, before any lockout check. Correct
    passwords can never be blocked; only wrong-password attempts count
    toward the 5-in-15-min throttle. Attackers with no password can no
    longer DoS a known account.
  - NEW-02: legacy tokens without `jti` are rejected by get_current_user
    (see deps.py). Combined with a rotated JWT_SECRET at deployment time,
    the revocation gap for pre-Phase-4 tokens is closed.
  - BUG-13: token_version is embedded in every JWT. Logout-all bumps the
    user's version and invalidates every prior session.
"""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, field_validator

from deps import (
    JWT_TTL,
    MAX_PASSWORD_LEN,
    SCHEME_BCRYPT_LEGACY,
    SCHEME_BCRYPT_SHA256,
    DUMMY_BCRYPT_HASH,
    create_token,
    db,
    get_current_user,
    hash_password,
    logger,
    password_ok,
    user_out,
    utcnow_iso,
    verify_password,
)
from services.rate_limit import (
    LOGIN_PER_IP,
    REGISTER_PER_IP,
    client_ip,
    email_lockout,
    enforce,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: EmailStr
    password: str
    display_name: str

    @field_validator("password")
    @classmethod
    def _password_ok(cls, v: str) -> str:
        if not isinstance(v, str) or len(v) > MAX_PASSWORD_LEN:
            raise ValueError(
                f"Password must be at most {MAX_PASSWORD_LEN} characters."
            )
        if not password_ok(v):
            raise ValueError(
                "Password must be at least 8 characters and contain a letter and a digit."
            )
        return v

    @field_validator("display_name")
    @classmethod
    def _name_ok(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= 60:
            raise ValueError("Display name must be 1–60 characters.")
        return v


class LoginIn(BaseModel):
    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def _password_len_ok(cls, v: str) -> str:
        if isinstance(v, str) and len(v) > MAX_PASSWORD_LEN:
            raise ValueError(
                f"Password must be at most {MAX_PASSWORD_LEN} characters."
            )
        return v


_REGISTER_GENERIC_ERROR = (
    "We couldn't create an account with those details. "
    "Please check your input and try again."
)


@router.post("/register", status_code=201)
async def register(body: RegisterIn, request: Request):
    await enforce(request, REGISTER_PER_IP, client_ip(request))

    email = body.email.lower().strip()
    existing = await db.users.find_one({"email": email})
    if existing:
        logger.info("register: duplicate email attempt for %s (masked as generic 400)", email)
        raise HTTPException(status_code=400, detail=_REGISTER_GENERIC_ERROR)

    doc = {
        "email": email,
        "password_hash": hash_password(body.password),
        "password_scheme": SCHEME_BCRYPT_SHA256,
        "display_name": body.display_name.strip(),
        "is_demo": False,
        "token_version": 0,
        "created_at": utcnow_iso(),
    }
    result = await db.users.insert_one(doc)
    doc["_id"] = result.inserted_id
    return {
        "user": user_out(doc),
        "token": create_token(str(result.inserted_id), token_version=0),
    }


@router.post("/login")
async def login(body: LoginIn, request: Request):
    """Password-first login (NEW-01 DoS fix).

    Order of operations:
      1. Per-IP rate limit (10/min).
      2. Look up user + verify password. If correct → reset per-email
         failure counter, mint a fresh token, return 200.
      3. If wrong → check lockout state (5 fails in 15 min) → 429 if locked,
         else record the failure and return 401.

    An attacker with no password can no longer keep a user locked out because
    the correct-password path never consults the lockout counter.
    """
    ip = client_ip(request)
    await enforce(request, LOGIN_PER_IP, ip)

    email = body.email.lower().strip()
    user = await db.users.find_one({"email": email})

    # BUG-05 V3 / R3-02: constant-time verification. Whether or not the user
    # exists we always run one bcrypt compare so response time doesn't leak
    # email existence. When the user is missing we compare against a fixed
    # module-level dummy digest and discard the result.
    if user is None:
        verify_password(body.password, DUMMY_BCRYPT_HASH, SCHEME_BCRYPT_SHA256)
        password_correct = False
        scheme = None
        stored_hash = ""
    else:
        scheme = user.get("password_scheme") or SCHEME_BCRYPT_LEGACY
        stored_hash = user.get("password_hash", "")
        password_correct = verify_password(body.password, stored_hash, scheme)

    if password_correct:
        # Wipe any accumulated wrong-password strikes for this email — the
        # legitimate owner just proved they know the credential.
        await email_lockout.reset(email)

        # Transparent bcrypt-scheme migration (BUG-06 legacy path).
        if scheme != SCHEME_BCRYPT_SHA256:
            try:
                await db.users.update_one(
                    {"_id": user["_id"]},
                    {
                        "$set": {
                            "password_hash": hash_password(body.password),
                            "password_scheme": SCHEME_BCRYPT_SHA256,
                        }
                    },
                )
                logger.info(
                    "login: migrated password hash to %s for user %s",
                    SCHEME_BCRYPT_SHA256,
                    user["_id"],
                )
            except Exception:
                logger.exception("login: password scheme migration failed")

        tv = int(user.get("token_version") or 0)
        return {"user": user_out(user), "token": create_token(str(user["_id"]), token_version=tv)}

    # ---- Wrong-password path only from here down ----
    lock_wait = await email_lockout.check_locked(email)
    if lock_wait:
        logger.info("login: email lockout hit for %s (wait=%ss)", email, lock_wait)
        raise HTTPException(
            status_code=429,
            detail=(
                "Too many failed attempts for this account. "
                "Please try again later."
            ),
            headers={"Retry-After": str(lock_wait)},
        )

    await email_lockout.record_failure(email)
    raise HTTPException(status_code=401, detail="Invalid email or password.")


@router.get("/me")
async def me(current: Annotated[dict, Depends(get_current_user)]):
    return user_out(current)


@router.post("/logout", status_code=204)
async def logout(current: Annotated[dict, Depends(get_current_user)]):
    """Revoke the current bearer token by inserting its `jti` into the denylist.

    Post-V2: legacy tokens without `jti` are rejected at the auth layer
    (TOKEN_LEGACY_REVOKED). This handler therefore always has a real jti to
    persist.
    """
    jti = current.get("_jti")
    exp_ts = current.get("_exp")
    if not jti:
        return None
    if isinstance(exp_ts, (int, float)):
        expires_at = datetime.fromtimestamp(int(exp_ts), tz=timezone.utc)
    else:
        expires_at = datetime.now(timezone.utc) + JWT_TTL
    try:
        await db.token_denylist.update_one(
            {"jti": jti},
            {
                "$set": {
                    "jti": jti,
                    "user_id": current["_id"],
                    "expires_at": expires_at,
                    "revoked_at": utcnow_iso(),
                }
            },
            upsert=True,
        )
    except Exception:
        logger.exception("logout: could not persist denylist entry for jti=%s", jti)
    return None


@router.post("/logout_all", status_code=204)
async def logout_all(current: Annotated[dict, Depends(get_current_user)]):
    """Invalidate every existing JWT for this user by bumping `token_version`.

    Rationale (BUG-13 / DEEP-07): each login mints a fresh JWT but does NOT
    invalidate prior tokens, so a stolen JWT can survive alongside the
    legitimate owner's session for up to 7 days. Bumping the version breaks
    that assumption — every prior token (including the caller's current one)
    fails the `tv == user.token_version` check in `get_current_user` on its
    next request and gets `SESSION_INVALIDATED`.

    Users can re-authenticate normally after calling this.
    """
    try:
        result = await db.users.update_one(
            {"_id": current["_id"]},
            {"$inc": {"token_version": 1}},
        )
        if not result.matched_count:
            logger.warning("logout_all: user %s not found", current["_id"])
    except Exception:
        logger.exception("logout_all: token_version bump failed for %s", current["_id"])
        # Bubble as 500 — the client should surface a retryable error.
        raise HTTPException(
            status_code=500,
            detail="Could not sign out all devices. Please try again.",
        )
    # Deliberately also insert the current jti into the denylist so the
    # caller's session is closed with an explicit revoke record, not just
    # via the version check. Belt-and-suspenders.
    jti = current.get("_jti")
    exp_ts = current.get("_exp")
    if jti:
        if isinstance(exp_ts, (int, float)):
            expires_at = datetime.fromtimestamp(int(exp_ts), tz=timezone.utc)
        else:
            expires_at = datetime.now(timezone.utc) + JWT_TTL
        try:
            await db.token_denylist.update_one(
                {"jti": jti},
                {
                    "$set": {
                        "jti": jti,
                        "user_id": current["_id"],
                        "expires_at": expires_at,
                        "revoked_at": utcnow_iso(),
                    }
                },
                upsert=True,
            )
        except Exception:
            logger.exception("logout_all: denylist upsert failed for jti=%s", jti)
    return None
