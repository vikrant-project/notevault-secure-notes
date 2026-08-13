"""Share-link endpoints: create + owner list + owner revoke + public read.

Public read is UNAUTHENTICATED. Everything else requires Bearer JWT.

Security hardening (Phase 4 audit):
- BUG-10: hard caps on active shares — 20 per note, 500 per user.
- BUG-04/12: the `?expire_now=1` debug seam is only honoured when
  NOTEVAULT_DEBUG is set to a truthy value; otherwise the param is silently
  ignored (route behaves identically to production).
- BUG-11: the public read endpoint returns a uniform 404 for EVERY invalid
  state (not-found, revoked, expired, note-in-trash). No distinguishable
  code or message is leaked to unauth callers.
"""
import asyncio
import os
from datetime import datetime, timedelta, timezone
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from deps import db, get_current_user, parse_object_id, utcnow_iso
from services.config import is_debug_enabled
from services.errors import CodedHTTPException
from services.rate_limit import PUBLIC_SHARE_PER_IP, client_ip, enforce
from services.shares import (
    EXPIRES_IN_ALLOWED,
    compute_expires_at,
    compute_status,
    generate_token,
    hash_token,
    public_origin,
)

notes_shares_router = APIRouter(prefix="/api/notes", tags=["shares"])
share_router = APIRouter(prefix="/api/shares", tags=["shares"])
public_share_router = APIRouter(prefix="/api/public/shares", tags=["shares"])

# ---- Caps ----
MAX_ACTIVE_SHARES_PER_NOTE = 20
# BUG-10 V2: auditor rightly flagged that "20/note × N notes" was effectively
# unlimited. The v1 per-user cap of 500 was too permissive; drop to 100 so
# the ceiling is meaningful. A user hitting 100 active links has almost
# certainly automated the API.
MAX_ACTIVE_SHARES_PER_USER = 100


# ---- Models ----

_ExpiresLiteral = Literal["24h", "7d", "30d", "never"]


class ShareCreate(BaseModel):
    """POST /api/notes/{note_id}/shares body."""

    expires_in: _ExpiresLiteral = Field(
        ..., description="Expiry window for the share link."
    )

    model_config = {"extra": "ignore"}


class ShareCreateResponse(BaseModel):
    id: str
    token: str
    url: str
    expires_at: Optional[str] = None
    created_at: str


class ShareRow(BaseModel):
    """Owner-visible share summary (never contains raw token or hash)."""

    id: str
    created_at: str
    expires_at: Optional[str] = None
    revoked_at: Optional[str] = None
    last_accessed_at: Optional[str] = None
    access_count: int = 0
    status: Literal["active", "expired", "revoked"]


class PublicNote(BaseModel):
    title: str
    body: str
    tags: List[str] = []
    updated_at: str


class PublicShareResponse(BaseModel):
    note: PublicNote
    owner_display_name: str


# ---- Helpers ----

def _share_row_out(doc: dict, now_iso: str) -> dict:
    return {
        "id": str(doc["_id"]),
        "created_at": doc["created_at"],
        "expires_at": doc.get("expires_at"),
        "revoked_at": doc.get("revoked_at"),
        "last_accessed_at": doc.get("last_accessed_at"),
        "access_count": int(doc.get("access_count", 0)),
        "status": compute_status(doc, now_iso),
    }


async def _own_note_or_404(user_id, note_id_raw: str) -> dict:
    nid = parse_object_id(note_id_raw)
    if not nid:
        raise HTTPException(status_code=404, detail="Note not found.")
    note = await db.notes.find_one({"_id": nid, "user_id": user_id, "deleted_at": None})
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")
    return note


def _active_share_filter(base: dict, now_iso: str) -> dict:
    """Build the filter that selects non-revoked, non-expired shares."""
    q = dict(base)
    q["revoked_at"] = None
    q["$or"] = [{"expires_at": None}, {"expires_at": {"$gt": now_iso}}]
    return q


# ---- Owner endpoints ----

@notes_shares_router.post(
    "/{note_id}/shares", status_code=201, response_model=ShareCreateResponse
)
async def create_share(
    note_id: str,
    body: ShareCreate,
    request: Request,
    current: Annotated[dict, Depends(get_current_user)],
):
    note = await _own_note_or_404(current["_id"], note_id)
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    # BUG-10: enforce per-note and per-user active caps BEFORE creating.
    per_note_count = await db.share_links.count_documents(
        _active_share_filter({"note_id": note["_id"], "user_id": current["_id"]}, now_iso)
    )
    if per_note_count >= MAX_ACTIVE_SHARES_PER_NOTE:
        raise CodedHTTPException(
            400,
            f"This note already has {MAX_ACTIVE_SHARES_PER_NOTE} active share links. "
            "Revoke one before creating another.",
            "TOO_MANY_ACTIVE_SHARES",
        )
    per_user_count = await db.share_links.count_documents(
        _active_share_filter({"user_id": current["_id"]}, now_iso)
    )
    if per_user_count >= MAX_ACTIVE_SHARES_PER_USER:
        raise CodedHTTPException(
            400,
            f"You've reached the account-wide limit of {MAX_ACTIVE_SHARES_PER_USER} "
            "active share links. Revoke unused ones to make room.",
            "USER_SHARE_LIMIT",
        )

    expires_at = compute_expires_at(body.expires_in, now)

    # Debug-only seam: forces expires_at into the past so tests can exercise
    # the EXPIRED branch of the public read endpoint. Gated behind
    # NOTEVAULT_DEBUG — silently ignored in production (BUG-04, BUG-12).
    if is_debug_enabled() and request.query_params.get("expire_now") == "1":
        expires_at = (now - timedelta(minutes=1)).isoformat()

    raw = generate_token()
    doc = {
        "note_id": note["_id"],
        "user_id": current["_id"],
        "token_hash": hash_token(raw),
        "created_at": now_iso,
        "expires_at": expires_at,
        "revoked_at": None,
        "last_accessed_at": None,
        "access_count": 0,
    }
    result = await db.share_links.insert_one(doc)

    origin = public_origin(request, os.environ.get("PUBLIC_APP_URL"))
    return {
        "id": str(result.inserted_id),
        "token": raw,
        "url": f"{origin}/s/{raw}",
        "expires_at": expires_at,
        "created_at": doc["created_at"],
    }


@notes_shares_router.get("/{note_id}/shares", response_model=List[ShareRow])
async def list_shares(
    note_id: str,
    current: Annotated[dict, Depends(get_current_user)],
):
    note = await _own_note_or_404(current["_id"], note_id)
    now_iso = utcnow_iso()
    cursor = db.share_links.find({"note_id": note["_id"], "user_id": current["_id"]}).sort(
        "created_at", -1
    )
    docs = await cursor.to_list(length=200)
    return [_share_row_out(d, now_iso) for d in docs]


@share_router.delete("/{share_id}", status_code=204)
async def revoke_share(
    share_id: str,
    current: Annotated[dict, Depends(get_current_user)],
):
    sid = parse_object_id(share_id)
    if not sid:
        raise HTTPException(status_code=404, detail="Share not found.")
    doc = await db.share_links.find_one({"_id": sid, "user_id": current["_id"]})
    if not doc:
        raise HTTPException(status_code=404, detail="Share not found.")
    if not doc.get("revoked_at"):
        await db.share_links.update_one(
            {"_id": sid}, {"$set": {"revoked_at": utcnow_iso()}}
        )
    return None


# ---- Public endpoint (unauthenticated) ----

async def _bump_access(share_id) -> None:
    try:
        await db.share_links.update_one(
            {"_id": share_id},
            {"$set": {"last_accessed_at": utcnow_iso()}, "$inc": {"access_count": 1}},
        )
    except Exception:
        pass


# Uniform 404 detail. BUG-11: this response is byte-for-byte identical for
# every failure state, so an unauth caller can't distinguish "never existed"
# from "revoked" from "expired" from "note trashed".
_PUBLIC_NOT_FOUND_DETAIL = "This shared note isn't available."


@public_share_router.get("/{token}", response_model=PublicShareResponse)
async def public_read_share(token: str, request: Request):
    # Per-IP rate limit: 60 requests / minute. Public endpoint is otherwise
    # unauthenticated so we can't rate-limit by user.
    await enforce(request, PUBLIC_SHARE_PER_IP, client_ip(request))

    th = hash_token(token)
    share = await db.share_links.find_one({"token_hash": th})
    if not share:
        raise HTTPException(status_code=404, detail=_PUBLIC_NOT_FOUND_DETAIL)

    if share.get("revoked_at"):
        raise HTTPException(status_code=404, detail=_PUBLIC_NOT_FOUND_DETAIL)
    exp = share.get("expires_at")
    now_iso = utcnow_iso()
    if exp and exp < now_iso:
        raise HTTPException(status_code=404, detail=_PUBLIC_NOT_FOUND_DETAIL)

    note = await db.notes.find_one({"_id": share["note_id"]})
    if not note or note.get("deleted_at"):
        raise HTTPException(status_code=404, detail=_PUBLIC_NOT_FOUND_DETAIL)

    owner = await db.users.find_one({"_id": share["user_id"]})
    owner_name = (owner or {}).get("display_name", "") or "Someone"

    # Fire-and-forget access bump.
    asyncio.create_task(_bump_access(share["_id"]))

    return {
        "note": {
            "title": note.get("title", "Untitled"),
            "body": note.get("body", "") or "",
            "tags": note.get("tags", []) or [],
            "updated_at": note.get("updated_at") or note.get("created_at") or now_iso,
        },
        "owner_display_name": owner_name,
    }
