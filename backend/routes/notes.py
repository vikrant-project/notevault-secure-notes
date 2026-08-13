"""Note CRUD, soft-delete, restore, permanent-delete."""
import re
from typing import Annotated, List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from deps import db, get_current_user, parse_object_id, utcnow_iso
from services.sanitize import strip_html
from services.tags import process_tags

router = APIRouter(prefix="/api/notes", tags=["notes"])

MAX_TITLE_LEN = 200
MAX_BODY_BYTES = 1024 * 1024  # 1 MB
SNIPPET_LEN = 140

# BUG-14 / DEEP-08 pagination caps.
MAX_LIST_LIMIT = 200
MAX_SKIP = 10000
DEFAULT_LIST_LIMIT = 200


class NoteCreate(BaseModel):
    """POST /api/notes body. All fields optional; defaults per spec.

    Defaults applied at handler layer:
      title → "Untitled" if empty/missing
      body  → "" if missing
      tags  → [] if missing
      folder_id → null (unfiled) if missing
    """

    folder_id: Optional[str] = None
    title: Optional[str] = None
    body: Optional[str] = None
    tags: Optional[List[str]] = None

    model_config = {"extra": "ignore"}


class NoteUpdate(BaseModel):
    """PATCH /api/notes/{note_id} body. Every field optional; use
    `exclude_unset=True` to preserve "field absent vs. explicit null" semantics.
    """

    folder_id: Optional[str] = None
    title: Optional[str] = None
    body: Optional[str] = None
    tags: Optional[List[str]] = None

    model_config = {"extra": "ignore"}


def _note_out(doc: dict, include_body: bool = True, include_snippet: bool = False) -> dict:
    out = {
        "id": str(doc["_id"]),
        "folder_id": str(doc["folder_id"]) if doc.get("folder_id") else None,
        "title": doc.get("title", "Untitled"),
        "tags": doc.get("tags", []) or [],
        "created_at": doc["created_at"],
        "updated_at": doc.get("updated_at", doc["created_at"]),
        "deleted_at": doc.get("deleted_at"),
    }
    if include_body:
        out["body"] = doc.get("body", "")
    if include_snippet:
        body = doc.get("body", "") or ""
        one_line = re.sub(r"\s+", " ", body).strip()
        out["snippet"] = one_line[:SNIPPET_LEN]
    return out


def _validate_title(title: Optional[str]) -> str:
    """Strip all HTML tags/attributes and cap length (BUG-07 V2 / DEEP-01).

    Titles are rendered in many contexts we don't directly control
    (browser tab title, share previews, non-React clients). Stripping at
    write time is the only way to guarantee downstream consumers get plain
    text. Length cap runs AFTER stripping so a `<script>...` tag doesn't
    bypass validation by inflating the character count.
    """
    if title is None:
        return "Untitled"
    cleaned = strip_html(title).strip() or "Untitled"
    if len(cleaned) > MAX_TITLE_LEN:
        raise HTTPException(status_code=400, detail=f"Title must be ≤ {MAX_TITLE_LEN} characters.")
    return cleaned


def _validate_body(body: Optional[str]) -> str:
    if body is None:
        return ""
    if len(body.encode("utf-8")) > MAX_BODY_BYTES:
        raise HTTPException(status_code=400, detail="Note body exceeds the 1 MB limit.")
    return body


async def _validate_folder(user_id: ObjectId, folder_id_raw: Optional[str]) -> Optional[ObjectId]:
    """Return the ObjectId of a live folder owned by the user, or None."""
    if not folder_id_raw:
        return None
    fid = parse_object_id(folder_id_raw)
    if not fid:
        raise HTTPException(status_code=404, detail="Folder not found.")
    folder = await db.folders.find_one({"_id": fid, "user_id": user_id, "deleted_at": None})
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")
    return fid


@router.get("")
async def list_notes(
    current: Annotated[dict, Depends(get_current_user)],
    folder_id: Optional[str] = Query(default=None),
    deleted: bool = Query(default=False),
    # BUG-14 / DEEP-08: explicit range constraints reject negative or
    # absurd values with 422 instead of silently coercing to defaults.
    skip: int = Query(default=0, ge=0, le=MAX_SKIP),
    limit: int = Query(default=DEFAULT_LIST_LIMIT, ge=1, le=MAX_LIST_LIMIT),
):
    q: dict = {"user_id": current["_id"]}
    if deleted:
        q["deleted_at"] = {"$ne": None}
    else:
        q["deleted_at"] = None
    if folder_id:
        fid = parse_object_id(folder_id)
        if not fid:
            return []
        q["folder_id"] = fid
    else:
        q["folder_id"] = None
    cursor = db.notes.find(q).sort("updated_at", -1).skip(skip).limit(limit)
    docs = await cursor.to_list(length=limit)
    if not docs:
        return []

    # Determine which notes have at least one active share (batched, single query).
    now_iso = utcnow_iso()
    note_ids = [d["_id"] for d in docs]
    active_share_note_ids: set = set()
    async for row in db.share_links.find(
        {
            "user_id": current["_id"],
            "note_id": {"$in": note_ids},
            "revoked_at": None,
            "$or": [{"expires_at": None}, {"expires_at": {"$gt": now_iso}}],
        },
        {"note_id": 1},
    ):
        active_share_note_ids.add(row["note_id"])

    result = []
    for d in docs:
        row = _note_out(d, include_body=False, include_snippet=True)
        row["has_active_share"] = d["_id"] in active_share_note_ids
        result.append(row)
    return result


@router.get("/{note_id}")
async def get_note(note_id: str, current: Annotated[dict, Depends(get_current_user)]):
    nid = parse_object_id(note_id)
    if not nid:
        raise HTTPException(status_code=404, detail="Note not found.")
    note = await db.notes.find_one({"_id": nid, "user_id": current["_id"], "deleted_at": None})
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")
    return _note_out(note)


@router.post("", status_code=201)
async def create_note(body: NoteCreate, current: Annotated[dict, Depends(get_current_user)]):
    folder_id = await _validate_folder(current["_id"], body.folder_id)
    title = _validate_title(body.title)
    text = _validate_body(body.body)
    tags = process_tags(body.tags)
    now = utcnow_iso()
    doc = {
        "user_id": current["_id"],
        "folder_id": folder_id,
        "title": title,
        "body": text,
        "tags": tags,
        "deleted_at": None,
        "created_at": now,
        "updated_at": now,
    }
    result = await db.notes.insert_one(doc)
    doc["_id"] = result.inserted_id
    return _note_out(doc)


@router.patch("/{note_id}")
async def update_note(
    note_id: str,
    body: NoteUpdate,
    current: Annotated[dict, Depends(get_current_user)],
):
    nid = parse_object_id(note_id)
    if not nid:
        raise HTTPException(status_code=404, detail="Note not found.")
    note = await db.notes.find_one({"_id": nid, "user_id": current["_id"], "deleted_at": None})
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")

    # `exclude_unset=True` distinguishes "field present in body" from "absent".
    patch = body.model_dump(exclude_unset=True)

    updates: dict = {}
    if "title" in patch:
        updates["title"] = _validate_title(patch.get("title"))
    if "body" in patch:
        updates["body"] = _validate_body(patch.get("body"))
    if "folder_id" in patch:
        updates["folder_id"] = await _validate_folder(current["_id"], patch.get("folder_id"))
    if "tags" in patch:
        updates["tags"] = process_tags(patch.get("tags"))

    if not updates:
        return _note_out(note)

    updates["updated_at"] = utcnow_iso()
    await db.notes.update_one({"_id": nid}, {"$set": updates})
    fresh = await db.notes.find_one({"_id": nid})
    return _note_out(fresh)


@router.delete("/{note_id}", status_code=204)
async def delete_note(note_id: str, current: Annotated[dict, Depends(get_current_user)]):
    nid = parse_object_id(note_id)
    if not nid:
        raise HTTPException(status_code=404, detail="Note not found.")
    result = await db.notes.update_one(
        {"_id": nid, "user_id": current["_id"], "deleted_at": None},
        {"$set": {"deleted_at": utcnow_iso(), "updated_at": utcnow_iso()}},
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Note not found.")
    return None


@router.post("/{note_id}/restore")
async def restore_note(note_id: str, current: Annotated[dict, Depends(get_current_user)]):
    nid = parse_object_id(note_id)
    if not nid:
        raise HTTPException(status_code=404, detail="Note not found.")
    note = await db.notes.find_one({"_id": nid, "user_id": current["_id"]})
    if not note or not note.get("deleted_at"):
        raise HTTPException(status_code=404, detail="Note not found.")

    updates: dict = {"deleted_at": None, "updated_at": utcnow_iso()}
    # If parent folder is deleted, restore to root.
    if note.get("folder_id"):
        parent = await db.folders.find_one({"_id": note["folder_id"], "user_id": current["_id"]})
        if not parent or parent.get("deleted_at"):
            updates["folder_id"] = None

    await db.notes.update_one({"_id": nid}, {"$set": updates})
    fresh = await db.notes.find_one({"_id": nid})
    return _note_out(fresh)


@router.delete("/{note_id}/permanent", status_code=204)
async def permanent_delete_note(
    note_id: str, current: Annotated[dict, Depends(get_current_user)]
):
    nid = parse_object_id(note_id)
    if not nid:
        raise HTTPException(status_code=404, detail="Note not found.")
    note = await db.notes.find_one({"_id": nid, "user_id": current["_id"]})
    if not note:
        raise HTTPException(status_code=404, detail="Note not found.")
    if not note.get("deleted_at"):
        raise HTTPException(status_code=409, detail="Note must be in Trash before permanent deletion.")
    # Cascade: remove any share_links attached to this note.
    await db.share_links.delete_many({"note_id": nid})
    await db.notes.delete_one({"_id": nid})
    return None
