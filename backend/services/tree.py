"""Folder tree operations: fetch, index by parent, walk descendants, cascade
soft-delete/restore. Depth is 0-based; MAX_DEPTH (=4) means max 5 levels deep.
"""
from typing import Optional

from bson import ObjectId

MAX_DEPTH = 4  # max value of folders.depth. 0..4 → 5 total levels.


async def fetch_all_user_folders(db, user_id: ObjectId, include_deleted: bool = False):
    q: dict = {"user_id": user_id}
    if not include_deleted:
        q["deleted_at"] = None
    return await db.folders.find(q).to_list(length=10000)


def build_children_map(folders):
    """Map parent_id (ObjectId | None) → list of child docs."""
    m: dict = {}
    for f in folders:
        pid = f.get("parent_id")
        m.setdefault(pid, []).append(f)
    return m


def collect_descendants(root_id: ObjectId, children_map: dict) -> list:
    """BFS list of descendant folder docs (excluding the root itself)."""
    result = []
    stack = list(children_map.get(root_id, []))
    while stack:
        f = stack.pop()
        result.append(f)
        stack.extend(children_map.get(f["_id"], []))
    return result


def is_descendant_of(candidate_id: ObjectId, ancestor_id: ObjectId, children_map: dict) -> bool:
    if candidate_id == ancestor_id:
        return True
    stack = list(children_map.get(ancestor_id, []))
    while stack:
        f = stack.pop()
        if f["_id"] == candidate_id:
            return True
        stack.extend(children_map.get(f["_id"], []))
    return False
