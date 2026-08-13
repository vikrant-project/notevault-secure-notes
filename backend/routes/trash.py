"""Trash listing + empty operations."""
import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from deps import db, get_current_user, utcnow_iso

router = APIRouter(prefix="/api/trash", tags=["trash"])

# BUG-14 / DEEP-08.
MAX_TRASH_LIMIT = 200
MAX_SKIP = 10000


def _folder_row(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "parent_id": str(doc["parent_id"]) if doc.get("parent_id") else None,
        "name": doc["name"],
        "depth": doc["depth"],
        "deleted_at": doc.get("deleted_at"),
        "updated_at": doc.get("updated_at"),
    }


def _note_row(doc: dict) -> dict:
    body = doc.get("body", "") or ""
    snippet = re.sub(r"\s+", " ", body).strip()[:140]
    return {
        "id": str(doc["_id"]),
        "folder_id": str(doc["folder_id"]) if doc.get("folder_id") else None,
        "title": doc.get("title", "Untitled"),
        "deleted_at": doc.get("deleted_at"),
        "updated_at": doc.get("updated_at"),
        "snippet": snippet,
    }


@router.get("")
async def list_trash(
    current: Annotated[dict, Depends(get_current_user)],
    # BUG-14 / DEEP-08: negative or absurd skip/limit values are rejected with
    # 422. Pagination applies to BOTH the folders and notes sub-lists after
    # they've been filtered to top-level-in-trash items.
    skip: int = Query(default=0, ge=0, le=MAX_SKIP),
    limit: int = Query(default=MAX_TRASH_LIMIT, ge=1, le=MAX_TRASH_LIMIT),
):
    user_id = current["_id"]

    # All folders (alive + deleted) so we can classify "top level in trash".
    folders = await db.folders.find({"user_id": user_id}).to_list(length=10000)
    alive_ids = {f["_id"] for f in folders if not f.get("deleted_at")}
    deleted_folders = [f for f in folders if f.get("deleted_at")]

    # Top-level trashed folder: parent is null OR parent is currently alive.
    top_folders = [
        f for f in deleted_folders
        if not f.get("parent_id") or f["parent_id"] in alive_ids
    ]
    top_folders.sort(key=lambda f: f.get("deleted_at") or "", reverse=True)
    top_folders = top_folders[skip : skip + limit]

    # Deleted notes whose parent folder is null or currently alive.
    deleted_notes = await db.notes.find(
        {"user_id": user_id, "deleted_at": {"$ne": None}}
    ).to_list(length=10000)
    top_notes = [
        n for n in deleted_notes
        if not n.get("folder_id") or n["folder_id"] in alive_ids
    ]
    top_notes.sort(key=lambda n: n.get("deleted_at") or "", reverse=True)
    top_notes = top_notes[skip : skip + limit]

    return {
        "folders": [_folder_row(f) for f in top_folders],
        "notes": [_note_row(n) for n in top_notes],
    }


@router.post("/empty", status_code=204)
async def empty_trash(current: Annotated[dict, Depends(get_current_user)]):
    # Cascade: remove any share_links attached to notes we're about to hard-delete.
    stale = await db.notes.find(
        {"user_id": current["_id"], "deleted_at": {"$ne": None}}, {"_id": 1}
    ).to_list(length=100000)
    stale_ids = [d["_id"] for d in stale]
    if stale_ids:
        await db.share_links.delete_many({"note_id": {"$in": stale_ids}})
    await db.notes.delete_many({"user_id": current["_id"], "deleted_at": {"$ne": None}})
    await db.folders.delete_many({"user_id": current["_id"], "deleted_at": {"$ne": None}})
    return None
