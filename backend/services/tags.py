"""Tag normalization and validation for NoteVault notes."""
import re
from typing import List, Optional

from services.errors import CodedHTTPException

MAX_TAGS_PER_NOTE = 10
MAX_TAG_LENGTH = 30

# After normalize (trim + lowercase):
# - length 1..30
# - first + last char must be [a-z0-9]
# - middle chars may include _ or -
TAG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9_-]{0,28}[a-z0-9])?$")


def normalize_tag(raw: str) -> str:
    if not isinstance(raw, str):
        raise CodedHTTPException(400, "Tag must be a string.", "INVALID_TAG")
    return raw.strip().lower()


def validate_tag(raw: str) -> str:
    """Normalize + validate a single tag; return the normalized value or raise 400."""
    if not isinstance(raw, str):
        raise CodedHTTPException(400, "Tag must be a string.", "INVALID_TAG")
    n = raw.strip().lower()
    if not n:
        raise CodedHTTPException(400, "Tag cannot be empty.", "INVALID_TAG")
    if len(n) > MAX_TAG_LENGTH:
        raise CodedHTTPException(
            400,
            f"Tag '{raw}' is too long (max {MAX_TAG_LENGTH} characters).",
            "INVALID_TAG",
        )
    if not TAG_RE.match(n):
        raise CodedHTTPException(
            400,
            f"Invalid tag '{raw}'. Use lowercase letters, digits, dashes or underscores; must start and end with a letter or digit.",
            "INVALID_TAG",
        )
    return n


def process_tags(raw: Optional[list]) -> List[str]:
    """Normalize, dedupe (case-insensitive), and enforce max count."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise CodedHTTPException(400, "Tags must be an array of strings.", "INVALID_TAG")
    seen: set = set()
    result: List[str] = []
    for t in raw:
        n = validate_tag(t)
        if n in seen:
            continue
        seen.add(n)
        result.append(n)
    if len(result) > MAX_TAGS_PER_NOTE:
        raise CodedHTTPException(
            400,
            f"Too many tags. Max {MAX_TAGS_PER_NOTE} per note.",
            "TOO_MANY_TAGS",
        )
    return result
