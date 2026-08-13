"""GET /api/search — full-text + tag AND filter over the current user's notes."""
import re
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from deps import db, get_current_user, parse_object_id
from services.errors import CodedHTTPException
from services.tags import validate_tag
from services.tree import build_children_map, collect_descendants, fetch_all_user_folders

router = APIRouter(prefix="/api/search", tags=["search"])

SNIPPET_LEN = 200
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
# BUG-14 / DEEP-08: skip is optional (paginated result), but validated.
MAX_SKIP = 10000


def _flatten_tag_params(raw_tags: List[str]) -> List[str]:
    """Accept both repeated `?tags=a&tags=b` and comma-separated `?tags=a,b`.
    Each tag is validated with the same rules as POST/PATCH (raises 400 on invalid).
    """
    out: List[str] = []
    for t in raw_tags:
        for piece in t.split(","):
            piece = piece.strip()
            if not piece:
                continue
            out.append(validate_tag(piece))  # normalizes to lowercase; raises INVALID_TAG on bad input
    return list(dict.fromkeys(out))


def _snippet_around(body: Optional[str], query: str, length: int = SNIPPET_LEN) -> str:
    body = (body or "").replace("\r", " ")
    one_line = re.sub(r"\s+", " ", body).strip()
    if not one_line:
        return ""
    if not query:
        return one_line[:length]
    q_lower = one_line.lower()
    query_lower = query.lower().strip()

    # Try exact phrase, then any word (longest first) for a natural excerpt.
    candidates = [query_lower] if query_lower else []
    words = [w for w in re.findall(r"[a-z0-9]+", query_lower) if len(w) > 1]
    words.sort(key=len, reverse=True)
    candidates.extend(words)

    idx = -1
    for cand in candidates:
        if not cand:
            continue
        found = q_lower.find(cand)
        if found != -1:
            idx = found
            break
    if idx == -1:
        return one_line[:length]

    start = max(0, idx - 60)
    end = min(len(one_line), start + length)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(one_line) else ""
    return prefix + one_line[start:end].strip() + suffix


def _note_out(doc: dict, q: str) -> dict:
    return {
        "id": str(doc["_id"]),
        "folder_id": str(doc["folder_id"]) if doc.get("folder_id") else None,
        "title": doc.get("title", "Untitled"),
        "snippet": _snippet_around(doc.get("body", ""), q),
        "tags": doc.get("tags", []) or [],
        "updated_at": doc.get("updated_at"),
        "score": doc.get("score"),
    }


@router.get("")
async def search(
    current: Annotated[dict, Depends(get_current_user)],
    q: Optional[str] = Query(default=None),
    tags: List[str] = Query(default_factory=list),
    folder_id: Optional[str] = Query(default=None),
    include_deleted: bool = Query(default=False),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    # BUG-14 / DEEP-08.
    skip: int = Query(default=0, ge=0, le=MAX_SKIP),
):
    q_norm = (q or "").strip()
    tag_list = _flatten_tag_params(tags)
    if not q_norm and not tag_list:
        raise HTTPException(
            status_code=400,
            detail="Provide a `q` search term or at least one `tags` filter.",
        )

    filter_doc: dict = {"user_id": current["_id"]}
    if not include_deleted:
        filter_doc["deleted_at"] = None
    if tag_list:
        filter_doc["tags"] = {"$all": tag_list}

    if folder_id:
        if folder_id == "root":
            filter_doc["folder_id"] = None
        else:
            fid = parse_object_id(folder_id)
            if not fid:
                raise HTTPException(status_code=404, detail="Folder not found.")
            root_folder = await db.folders.find_one({"_id": fid, "user_id": current["_id"]})
            if not root_folder:
                raise HTTPException(status_code=404, detail="Folder not found.")
            all_folders = await fetch_all_user_folders(db, current["_id"], include_deleted=False)
            cmap = build_children_map(all_folders)
            descendants = collect_descendants(fid, cmap)
            subtree_ids = [fid, *[d["_id"] for d in descendants]]
            filter_doc["folder_id"] = {"$in": subtree_ids}

    fetch_limit = limit + 1  # +1 to detect truncation
    if q_norm:
        filter_doc["$text"] = {"$search": q_norm}
        projection = {"score": {"$meta": "textScore"}}
        cursor = (
            db.notes.find(filter_doc, projection)
            .sort([("score", {"$meta": "textScore"}), ("updated_at", -1)])
            .skip(skip)
            .limit(fetch_limit)
        )
    else:
        cursor = db.notes.find(filter_doc).sort("updated_at", -1).skip(skip).limit(fetch_limit)

    docs = await cursor.to_list(length=fetch_limit)
    truncated = len(docs) > limit
    docs = docs[:limit]

    return {
        "items": [_note_out(d, q_norm) for d in docs],
        "total_estimated": len(docs),
        "truncated": truncated,
    }
