"""Shared runtime deps for NoteVault: env, db, logger, JWT helpers, auth guard.

V2 audit hardening:
- BUG-02 V2 / NEW-02: legacy JWTs missing `jti` are rejected with 401 code
  TOKEN_LEGACY_REVOKED. Combined with a rotated JWT_SECRET (see server startup),
  this closes the revocation gap for pre-Phase-4 tokens.
- BUG-13 / DEEP-07: JWTs now embed the issuing user's `token_version`.
  A logout_all endpoint bumps that value; get_current_user rejects tokens
  whose payload version is stale.
"""
from dotenv import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

import base64
import hashlib
import logging
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Optional

import bcrypt
import jwt
from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from motor.motor_asyncio import AsyncIOMotorClient

from services.errors import CodedHTTPException

# ---- logging ----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("notevault")


# ---- JWT secret bootstrap ----
def _ensure_jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET")
    if secret:
        return secret
    # `token_urlsafe(64)` yields ~86 chars of URL-safe entropy — plenty for HS256.
    secret = secrets.token_urlsafe(64)
    env_path = ROOT_DIR / ".env"
    try:
        existing = env_path.read_text() if env_path.exists() else ""
        if "JWT_SECRET="your_sanitized_secret_here"\n"):
                existing += "\n"
            existing += f'JWT_SECRET="your_sanitized_secret_here"\n'
            env_path.write_text(existing)
            logger.info("Generated and persisted new JWT_SECRET to .env")
    except OSError as e:
        logger.warning("Could not persist JWT_SECRET to .env (%s); using in-memory secret", e)
    os.environ["JWT_SECRET"] = secret
    return secret


JWT_SECRET = _ensure_jwt_secret()
JWT_ALGORITHM = "HS256"
JWT_TTL = timedelta(days=7)

# ---- Mongo ----
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME", "notevault")

mongo_client = AsyncIOMotorClient(MONGO_URL)
db = mongo_client[DB_NAME]


# ---- password helpers ----
_PASSWORD_RE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d).{8,}$")
MAX_PASSWORD_LEN = 128

SCHEME_BCRYPT_SHA256 = "bcrypt_sha256_v1"
SCHEME_BCRYPT_LEGACY = "bcrypt"


def password_ok(pw: str) -> bool:
    if not isinstance(pw, str):
        return False
    if len(pw) > MAX_PASSWORD_LEN:
        return False
    return bool(_PASSWORD_RE.match(pw))


def _sha256_b64(pw: str) -> bytes:
    digest = hashlib.sha256(pw.encode("utf-8")).digest()
    return base64.b64encode(digest)


def hash_password(plain: str) -> str:
    pre = _sha256_b64(plain)
    return bcrypt.hashpw(pre, bcrypt.gensalt(rounds=12)).decode("utf-8")


# BUG-05 V3 / R3-02: constant-time login. When the requested email doesn't
# exist we still need to run bcrypt so the response time matches the "user
# exists but wrong password" path. This module-level dummy digest is
# generated ONCE at import time using the exact same pipeline as real
# passwords (SHA-256 pre-hash + bcrypt cost 12), so verifying against it
# takes the same CPU as verifying a legitimate hash.
DUMMY_BCRYPT_HASH: str = hash_password(
    "notevault-constant-time-decoy-do-not-use-as-actual-password-8x2s"
)


def _verify_bcrypt(pw_bytes: bytes, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw_bytes, hashed.encode("utf-8"))
    except (ValueError, TypeError):
        logger.warning("verify_password: malformed hash encountered")
        return False


def verify_password(plain: str, hashed: str, scheme: Optional[str] = None) -> bool:
    if not hashed:
        return False
    if len(plain) > MAX_PASSWORD_LEN:
        return False
    if scheme == SCHEME_BCRYPT_SHA256:
        return _verify_bcrypt(_sha256_b64(plain), hashed)
    return _verify_bcrypt(plain.encode("utf-8"), hashed)


# ---- JWT helpers ----
def create_token(user_id: str, token_version: int = 0) -> str:
    """Emit a signed JWT with a random `jti` (for revocation) and the caller's
    `token_version` snapshot (for logout-all).
    """
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "iat": int(now.timestamp()),
        "exp": int((now + JWT_TTL).timestamp()),
        "jti": uuid.uuid4().hex,
        "tv": int(token_version or 0),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


bearer_scheme = HTTPBearer(auto_error=False)


async def _is_jti_revoked(jti: str) -> bool:
    if not jti:
        return False
    doc = await db.token_denylist.find_one({"jti": jti})
    return doc is not None


class _AuthError(CodedHTTPException):
    """401 with a machine-readable `code` field so clients can render targeted UX."""

    def __init__(self, detail: str, code: str):
        super().__init__(401, detail, code)


async def get_current_user(
    credentials: Annotated[Optional[HTTPAuthorizationCredentials], Depends(bearer_scheme)],
) -> dict:
    if credentials is None or not credentials.credentials:
        raise _AuthError("Not authenticated", "NOT_AUTHENTICATED")
    token = credentials.credentials
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise _AuthError("Token expired", "TOKEN_EXPIRED")
    except jwt.InvalidTokenError:
        raise _AuthError("Invalid token", "TOKEN_INVALID")

    sub = payload.get("sub")
    if not sub:
        raise _AuthError("Invalid token payload", "TOKEN_INVALID")

    # NEW-02: Legacy tokens (issued before Phase 4) have no `jti`. There's no
    # way to revoke them, so we refuse to trust them at all. Client should
    # prompt the user to log in again.
    jti = payload.get("jti")
    if not jti:
        raise _AuthError(
            "Please log in again.",
            "TOKEN_LEGACY_REVOKED",
        )

    if await _is_jti_revoked(jti):
        raise _AuthError("Token has been revoked", "TOKEN_REVOKED")

    try:
        oid = ObjectId(sub)
    except (InvalidId, TypeError):
        raise _AuthError("Invalid token subject", "TOKEN_INVALID")

    user = await db.users.find_one({"_id": oid})
    if not user:
        raise _AuthError("User not found", "USER_NOT_FOUND")

    # BUG-13 / DEEP-07: token_version check. If a "logout everywhere" was
    # issued after this token was minted, reject.
    stored_tv = int(user.get("token_version") or 0)
    tok_tv = int(payload.get("tv") or 0)
    if tok_tv != stored_tv:
        raise _AuthError(
            "All sessions were revoked. Please log in again.",
            "SESSION_INVALIDATED",
        )

    user["_jti"] = jti
    user["_exp"] = payload.get("exp")
    return user


# ---- utility ----
def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def user_out(doc: dict) -> dict:
    created = doc.get("created_at")
    if isinstance(created, datetime):
        created_str = created.isoformat()
    else:
        created_str = str(created) if created else utcnow_iso()
    return {
        "id": str(doc["_id"]),
        "email": doc["email"],
        "display_name": doc.get("display_name", ""),
        "is_demo": bool(doc.get("is_demo", False)),
        "created_at": created_str,
    }


def parse_object_id(s: str) -> Optional[ObjectId]:
    try:
        return ObjectId(s)
    except (InvalidId, TypeError):
        return None
