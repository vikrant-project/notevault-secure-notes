"""Folder CRUD + cascade soft-delete/restore for NoteVault Phase 2."""
from typing import Annotated, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from deps import db, get_current_user, parse_object_id, utcnow_iso
from services.errors import CodedHTTPException
from services.tree import (
    MAX_DEPTH,
    build_children_map,
    collect_descendants,
    fetch_all_user_folders,
    is_descendant_of,
)

router = APIRouter(prefix="/api/folders", tags=["folders"])

# BUG-15: per-user global folder cap. 200 is generous for real humans and
# stops resource-exhaustion / spammy scripting. Counted against non-deleted
# folders only, so soft-deletes free up quota.
MAX_ACTIVE_FOLDERS_PER_USER = 200


class FolderCreate(BaseModel):
    name: str
    parent_id: Optional[str] = None

    @field_validator("name")
    @classmethod
    def _name_ok(cls, v: str) -> str:
        v = (v or "").strip()
        if not 1 <= len(v) <= 80:
            raise ValueError("Folder name must be 1–80 characters.")
        return v


class FolderUpdate(BaseModel):
    """PATCH /api/folders/{id} body.

    All fields are optional; use Pydantic's `exclude_unset=True` in the handler
    to distinguish "field absent" from "field explicitly set to null".
    parent_id: null means "move to root".
    """

    name: Optional[str] = None
    parent_id: Optional[str] = None

    model_config = {"extra": "ignore"}


def _folder_out(doc: dict) -> dict:
    return {
        "id": str(doc["_id"]),
        "parent_id": str(doc["parent_id"]) if doc.get("parent_id") else None,
        "name": doc["name"],
        "depth": doc["depth"],
        "created_at": doc["created_at"],
        "updated_at": doc.get("updated_at", doc["created_at"]),
        "deleted_at": doc.get("deleted_at"),
    }


async def _resolve_parent(user_id: ObjectId, parent_id_raw: Optional[str]) -> Optional[dict]:
    if not parent_id_raw:
        return None
    pid = parse_object_id(parent_id_raw)
    if not pid:
        raise HTTPException(status_code=404, detail="Parent folder not found.")
    parent = await db.folders.find_one({"_id": pid, "user_id": user_id, "deleted_at": None})
    if not parent:
        raise HTTPException(status_code=404, detail="Parent folder not found.")
    return parent


@router.get("")
async def list_folders(current: Annotated[dict, Depends(get_current_user)]):
    folders = await fetch_all_user_folders(db, current["_id"], include_deleted=False)
    return [_folder_out(f) for f in folders]


@router.post("", status_code=201)
async def create_folder(
    body: FolderCreate, current: Annotated[dict, Depends(get_current_user)]
):
    # BUG-15: enforce per-user active-folder cap BEFORE anything else so
    # the counter stays authoritative even for otherwise-invalid requests.
    active_count = await db.folders.count_documents(
        {"user_id": current["_id"], "deleted_at": None}
    )
    if active_count >= MAX_ACTIVE_FOLDERS_PER_USER:
        raise CodedHTTPException(
            400,
            f"Maximum {MAX_ACTIVE_FOLDERS_PER_USER} folders per user.",
            "USER_FOLDER_LIMIT",
        )

    parent = await _resolve_parent(current["_id"], body.parent_id)
    depth = 0 if parent is None else parent["depth"] + 1
    if depth > MAX_DEPTH:
        raise CodedHTTPException(400, f"Max folder nesting depth is {MAX_DEPTH + 1} levels.", "MAX_DEPTH")

    now = utcnow_iso()
    doc = {
        "user_id": current["_id"],
        "parent_id": parent["_id"] if parent else None,
        "name": body.name.strip(),
        "depth": depth,
        "deleted_at": None,
        "created_at": now,
        "updated_at": now,
    }
    result = await db.folders.insert_one(doc)
    doc["_id"] = result.inserted_id
    return _folder_out(doc)


@router.patch("/{folder_id}")
async def update_folder(
    folder_id: str,
    body: FolderUpdate,
    current: Annotated[dict, Depends(get_current_user)],
):
    fid = parse_object_id(folder_id)
    if not fid:
        raise HTTPException(status_code=404, detail="Folder not found.")
    folder = await db.folders.find_one({"_id": fid, "user_id": current["_id"], "deleted_at": None})
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")

    # `exclude_unset=True` preserves "explicit null vs. absent" semantics.
    patch = body.model_dump(exclude_unset=True)

    updates: dict = {}
    now = utcnow_iso()

    # Rename
    if "name" in patch:
        new_name = (patch.get("name") or "").strip()
        if not 1 <= len(new_name) <= 80:
            raise HTTPException(status_code=400, detail="Folder name must be 1–80 characters.")
        updates["name"] = new_name

    # Move (parent_id key present in body — value can be null for "move to root")
    move_requested = "parent_id" in patch
    depth_updates: list = []  # list of (folder_doc, new_depth) for descendants
    new_depth: Optional[int] = None
    new_parent_id: Optional[ObjectId] = None

    if move_requested:
        raw_new_parent = patch.get("parent_id")
        if raw_new_parent:
            new_parent = await _resolve_parent(current["_id"], raw_new_parent)
            new_parent_id = new_parent["_id"]
            new_depth = new_parent["depth"] + 1
        else:
            new_parent_id = None
            new_depth = 0

        # Cycle check: new parent can't be self or a descendant of self.
        all_folders = await fetch_all_user_folders(db, current["_id"], include_deleted=False)
        cmap = build_children_map(all_folders)
        if new_parent_id is not None and is_descendant_of(new_parent_id, fid, cmap):
            raise CodedHTTPException(400, "Cannot move a folder under itself or one of its descendants.", "CYCLE")

        # Depth check across the whole subtree.
        descendants = collect_descendants(fid, cmap)
        delta = new_depth - folder["depth"]
        max_desc_depth_after = max((d["depth"] for d in descendants), default=folder["depth"]) + delta
        if max_desc_depth_after > MAX_DEPTH:
            raise CodedHTTPException(400, f"Move would exceed max nesting depth ({MAX_DEPTH + 1} levels).", "MAX_DEPTH")

        for d in descendants:
            depth_updates.append((d, d["depth"] + delta))

        updates["parent_id"] = new_parent_id
        updates["depth"] = new_depth

    if not updates:
        return _folder_out(folder)

    updates["updated_at"] = now
    await db.folders.update_one({"_id": fid}, {"$set": updates})

    # Persist descendant depth changes.
    for d, nd in depth_updates:
        await db.folders.update_one({"_id": d["_id"]}, {"$set": {"depth": nd, "updated_at": now}})

    fresh = await db.folders.find_one({"_id": fid})
    return _folder_out(fresh)


@router.delete("/{folder_id}", status_code=204)
async def delete_folder(folder_id: str, current: Annotated[dict, Depends(get_current_user)]):
    fid = parse_object_id(folder_id)
    if not fid:
        raise HTTPException(status_code=404, detail="Folder not found.")
    folder = await db.folders.find_one({"_id": fid, "user_id": current["_id"], "deleted_at": None})
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found.")

    now = utcnow_iso()

    # Cascade: all non-deleted descendants (folders + their notes).
    all_folders = await fetch_all_user_folders(db, current["_id"], include_deleted=False)
    cmap = build_children_map(all_folders)
    descendants = collect_descendants(fid, cmap)
    folder_ids_to_delete = [fid, *[d["_id"] for d in descendants]]

    await db.folders.update_many(
        {"_id": {"$in": folder_ids_to_delete}, "user_id": current["_id"], "deleted_at": None},
        {"$set": {"deleted_at": now, "updated_at": now}},
    )
    await db.notes.update_many(
        {
            "user_id": current["_id"],
            "folder_id": {"$in": folder_ids_to_delete},
            "deleted_at": None,
        },
        {"$set": {"deleted_at": now, "updated_at": now}},
    )
    return None


@router.post("/{folder_id}/restore")
async def restore_folder(folder_id: str, current: Annotated[dict, Depends(get_current_user)]):
    fid = parse_object_id(folder_id)
    if not fid:
        raise HTTPException(status_code=404, detail="Folder not found.")
    folder = await db.folders.find_one({"_id": fid, "user_id": current["_id"]})
    if not folder or not folder.get("deleted_at"):
        raise HTTPException(status_code=404, detail="Folder not found.")

    baseline = folder["deleted_at"]
    now = utcnow_iso()

    # If parent is currently deleted, reparent to root (safer than dangling).
    reparented = False
    parent_id = folder.get("parent_id")
    if parent_id:
        parent = await db.folders.find_one({"_id": parent_id, "user_id": current["_id"]})
        if not parent or parent.get("deleted_at"):
            reparented = True
    # Fetch ALL user folders (including deleted) to traverse descendants.
    all_folders = await fetch_all_user_folders(db, current["_id"], include_deleted=True)
    cmap = build_children_map(all_folders)
    descendants = collect_descendants(fid, cmap)

    # Compute depth delta if we reparent to root.
    delta = -folder["depth"] if reparented else 0

    # Restore folder itself.
    self_updates: dict = {"deleted_at": None, "updated_at": now}
    if reparented:
        self_updates["parent_id"] = None
        self_updates["depth"] = 0
    await db.folders.update_one({"_id": fid}, {"$set": self_updates})

    # Restore descendants that were cascaded (deleted_at >= baseline) and apply
    # depth delta so the whole subtree stays consistent.
    for d in descendants:
        set_doc: dict = {"updated_at": now}
        if d.get("deleted_at") and d["deleted_at"] >= baseline:
            set_doc["deleted_at"] = None
        if delta:
            set_doc["depth"] = d["depth"] + delta
        # Only persist if there's something to change.
        if set_doc.keys() - {"updated_at"}:
            await db.folders.update_one({"_id": d["_id"]}, {"$set": set_doc})

    # Restore notes under the whole subtree that were cascaded at/after baseline.
    subtree_ids = [fid, *[d["_id"] for d in descendants]]
    await db.notes.update_many(
        {
            "user_id": current["_id"],
            "folder_id": {"$in": subtree_ids},
            "deleted_at": {"$ne": None, "$gte": baseline},
        },
        {"$set": {"deleted_at": None, "updated_at": now}},
    )

    fresh = await db.folders.find_one({"_id": fid})
    return _folder_out(fresh)
