"""GET /api/tags — aggregated tag counts for the current user."""
from typing import Annotated

from fastapi import APIRouter, Depends

from deps import db, get_current_user

router = APIRouter(prefix="/api/tags", tags=["tags"])


@router.get("")
async def list_tags(current: Annotated[dict, Depends(get_current_user)]):
    """Return distinct tags across the user's non-deleted notes, sorted by count desc, name asc."""
    pipeline = [
        {"$match": {"user_id": current["_id"], "deleted_at": None, "tags": {"$exists": True, "$ne": []}}},
        {"$unwind": "$tags"},
        {"$group": {"_id": "$tags", "count": {"$sum": 1}}},
        {"$sort": {"count": -1, "_id": 1}},
        {"$project": {"_id": 0, "name": "$_id", "count": 1}},
    ]
    return await db.notes.aggregate(pipeline).to_list(length=1000)
