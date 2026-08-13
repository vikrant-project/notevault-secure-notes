"""NoteVault Phase 3 backend tests: tags + search.

Covers:
- POST/PATCH note tag normalization, dedup, validation, cap.
- GET /api/tags aggregate + cross-user isolation.
- GET /api/search q, tags AND, comma-separated, folder subtree,
  root filter, include_deleted, truncation.
"""
import os
import uuid
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL")
if not BASE_URL:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip()
                break
BASE_URL = BASE_URL.rstrip("/")


def _mkuser():
    email = f"tester_{uuid.uuid4().hex[:10]}@example.com"
    r = requests.post(f"{BASE_URL}/api/auth/register", json={
        "email": email, "password": "Passw0rd!", "display_name": "T"
    }, timeout=15)
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    return email, token, s


@pytest.fixture(scope="module")
def u1():
    email, token, s = _mkuser()
    return {"email": email, "token": token, "s": s}


@pytest.fixture(scope="module")
def u2():
    email, token, s = _mkuser()
    return {"email": email, "token": token, "s": s}


# ---------- OpenAPI ----------
def test_openapi_lists_phase3_routes():
    r = requests.get(f"{BASE_URL}/api/openapi.json", timeout=15)
    assert r.status_code == 200
    paths = r.json().get("paths", {})
    assert "/api/tags" in paths
    assert "/api/search" in paths


# ---------- Tag normalization ----------
def test_tag_dedup_and_lowercase(u1):
    r = u1["s"].post(f"{BASE_URL}/api/notes",
                     json={"title": "N", "body": "b",
                           "tags": ["Work", "work ", "URGENT", "urgent"]}, timeout=15)
    assert r.status_code == 201, r.text
    assert r.json()["tags"] == ["work", "urgent"]


@pytest.mark.parametrize("bad", ["bad tag", "-nope", "nope_", "", 123, "x" * 31])
def test_invalid_tags_400(u1, bad):
    r = u1["s"].post(f"{BASE_URL}/api/notes",
                     json={"title": "N", "body": "", "tags": [bad]}, timeout=15)
    assert r.status_code == 400, f"{bad!r} got {r.status_code}: {r.text}"
    body = r.json()
    # code lives in detail dict or top-level depending on error path
    code = body.get("code") or (body.get("detail") if isinstance(body.get("detail"), dict) else {}).get("code")
    assert code == "INVALID_TAG", body


def test_too_many_tags(u1):
    # 11 unique valid tags → 400 TOO_MANY_TAGS
    tags11 = [f"t{i}" for i in range(11)]
    r = u1["s"].post(f"{BASE_URL}/api/notes",
                     json={"title": "N", "body": "", "tags": tags11}, timeout=15)
    assert r.status_code == 400
    body = r.json()
    code = body.get("code") or (body.get("detail") if isinstance(body.get("detail"), dict) else {}).get("code")
    assert code == "TOO_MANY_TAGS", body

    # 15 dedup to 10 → 201
    tags15 = [f"t{i}" for i in range(10)] + [f"t{i}" for i in range(5)]
    r2 = u1["s"].post(f"{BASE_URL}/api/notes",
                      json={"title": "N", "body": "", "tags": tags15}, timeout=15)
    assert r2.status_code == 201, r2.text
    assert len(r2.json()["tags"]) == 10


def test_patch_updates_tags_and_revalidates(u1):
    n = u1["s"].post(f"{BASE_URL}/api/notes",
                     json={"title": "P", "body": "", "tags": ["one"]}, timeout=15).json()
    p = u1["s"].patch(f"{BASE_URL}/api/notes/{n['id']}",
                      json={"tags": ["Two", "two", "three"]}, timeout=15)
    assert p.status_code == 200
    assert p.json()["tags"] == ["two", "three"]

    bad = u1["s"].patch(f"{BASE_URL}/api/notes/{n['id']}",
                        json={"tags": ["bad tag"]}, timeout=15)
    assert bad.status_code == 400


def test_get_note_and_list_include_tags(u1):
    n = u1["s"].post(f"{BASE_URL}/api/notes",
                     json={"title": "T", "body": "", "tags": ["alpha", "beta"]}, timeout=15).json()
    g = u1["s"].get(f"{BASE_URL}/api/notes/{n['id']}", timeout=15).json()
    assert "tags" in g and set(g["tags"]) == {"alpha", "beta"}
    lst = u1["s"].get(f"{BASE_URL}/api/notes", timeout=15).json()
    # each row should include tags key
    assert all("tags" in row for row in lst)


# ---------- /api/tags aggregate ----------
@pytest.fixture(scope="module")
def tagged_user():
    """User with well-known tagged notes for aggregate + search tests."""
    _, _, s = _mkuser()
    # notes with tags
    ids = {}
    ids["a"] = s.post(f"{BASE_URL}/api/notes",
                      json={"title": "Apple note", "body": "I love apple pie today",
                            "tags": ["work", "urgent"]}, timeout=15).json()["id"]
    ids["b"] = s.post(f"{BASE_URL}/api/notes",
                      json={"title": "Hello title", "body": "greeting world",
                            "tags": ["work"]}, timeout=15).json()["id"]
    ids["c"] = s.post(f"{BASE_URL}/api/notes",
                      json={"title": "Banana", "body": "banana split, no apple here",
                            "tags": ["personal", "urgent"]}, timeout=15).json()["id"]
    ids["d_deleted"] = s.post(f"{BASE_URL}/api/notes",
                              json={"title": "old apple", "body": "apple gone",
                                    "tags": ["archived"]}, timeout=15).json()["id"]
    s.delete(f"{BASE_URL}/api/notes/{ids['d_deleted']}", timeout=15)
    return {"s": s, "ids": ids}


def test_tags_aggregate_sorted(tagged_user):
    r = tagged_user["s"].get(f"{BASE_URL}/api/tags", timeout=15)
    assert r.status_code == 200
    data = r.json()
    names = {row["name"]: row["count"] for row in data}
    # deleted note's "archived" excluded
    assert "archived" not in names
    assert names.get("work") == 2
    assert names.get("urgent") == 2
    assert names.get("personal") == 1
    # sort: count desc then name asc → first two should be work/urgent tied, then personal
    counts = [r["count"] for r in data]
    assert counts == sorted(counts, reverse=True)
    # Among ties (work=2, urgent=2) names alphabetical: urgent < work
    top_names = [r["name"] for r in data if r["count"] == 2]
    assert top_names == sorted(top_names)


def test_tags_cross_user_isolation(tagged_user, u2):
    r = u2["s"].get(f"{BASE_URL}/api/tags", timeout=15)
    assert r.status_code == 200
    # u2 has no notes with tags (fresh user); ensure none of tagged_user's tags appear
    names = {row["name"] for row in r.json()}
    assert not (names & {"work", "urgent", "personal"})


# ---------- /api/search ----------
def test_search_requires_q_or_tags(tagged_user):
    r = tagged_user["s"].get(f"{BASE_URL}/api/search", timeout=15)
    assert r.status_code == 400


def test_search_body_match_snippet(tagged_user):
    r = tagged_user["s"].get(f"{BASE_URL}/api/search", params={"q": "apple"}, timeout=15)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) >= 1
    it = items[0]
    assert isinstance(it["score"], (int, float))
    assert "apple" in it["snippet"].lower()
    assert len(it["snippet"]) <= 220  # allow for ellipses


def test_search_title_match(tagged_user):
    r = tagged_user["s"].get(f"{BASE_URL}/api/search", params={"q": "hello"}, timeout=15)
    assert r.status_code == 200
    items = r.json()["items"]
    assert any(it["title"] == "Hello title" for it in items)


def test_search_tags_and(tagged_user):
    # tags=work&tags=urgent → only note a
    r = tagged_user["s"].get(f"{BASE_URL}/api/search",
                             params=[("tags", "work"), ("tags", "urgent")], timeout=15)
    assert r.status_code == 200
    ids = {it["id"] for it in r.json()["items"]}
    assert ids == {tagged_user["ids"]["a"]}


def test_search_tags_comma(tagged_user):
    r = tagged_user["s"].get(f"{BASE_URL}/api/search",
                             params={"tags": "work,urgent"}, timeout=15)
    assert r.status_code == 200
    ids = {it["id"] for it in r.json()["items"]}
    assert ids == {tagged_user["ids"]["a"]}


def test_search_folder_subtree(u1):
    s = u1["s"]
    # A > B
    A = s.post(f"{BASE_URL}/api/folders", json={"name": "SA"}, timeout=15).json()
    B = s.post(f"{BASE_URL}/api/folders", json={"name": "SB", "parent_id": A["id"]}, timeout=15).json()
    # note inside subtree
    inside = s.post(f"{BASE_URL}/api/notes",
                    json={"folder_id": B["id"], "title": "Xin", "body": "pineapple inside"},
                    timeout=15).json()
    # note outside
    outside = s.post(f"{BASE_URL}/api/notes",
                     json={"title": "Xout", "body": "pineapple outside"}, timeout=15).json()

    r = s.get(f"{BASE_URL}/api/search",
              params={"q": "pineapple", "folder_id": A["id"]}, timeout=15)
    assert r.status_code == 200
    ids = {it["id"] for it in r.json()["items"]}
    assert inside["id"] in ids
    assert outside["id"] not in ids


def test_search_folder_root(u1):
    s = u1["s"]
    unfiled = s.post(f"{BASE_URL}/api/notes",
                     json={"title": "unf", "body": "kiwifruit unfiled"}, timeout=15).json()
    f = s.post(f"{BASE_URL}/api/folders", json={"name": "SR"}, timeout=15).json()
    filed = s.post(f"{BASE_URL}/api/notes",
                   json={"folder_id": f["id"], "title": "f", "body": "kiwifruit filed"},
                   timeout=15).json()
    r = s.get(f"{BASE_URL}/api/search",
              params={"q": "kiwifruit", "folder_id": "root"}, timeout=15)
    ids = {it["id"] for it in r.json()["items"]}
    assert unfiled["id"] in ids
    assert filed["id"] not in ids


def test_search_include_deleted_toggle(u1):
    s = u1["s"]
    n = s.post(f"{BASE_URL}/api/notes",
               json={"title": "delme", "body": "watermelon here"}, timeout=15).json()
    s.delete(f"{BASE_URL}/api/notes/{n['id']}", timeout=15)

    r1 = s.get(f"{BASE_URL}/api/search", params={"q": "watermelon"}, timeout=15)
    ids1 = {it["id"] for it in r1.json()["items"]}
    assert n["id"] not in ids1

    r2 = s.get(f"{BASE_URL}/api/search",
               params={"q": "watermelon", "include_deleted": "true"}, timeout=15)
    ids2 = {it["id"] for it in r2.json()["items"]}
    assert n["id"] in ids2


def test_search_truncation():
    _, _, s = _mkuser()
    # 51 tagged notes
    for i in range(51):
        r = s.post(f"{BASE_URL}/api/notes",
                   json={"title": f"n{i}", "body": "", "tags": ["bulk"]}, timeout=15)
        assert r.status_code == 201
    r = s.get(f"{BASE_URL}/api/search", params={"tags": "bulk", "limit": 50}, timeout=15)
    assert r.status_code == 200
    data = r.json()
    assert data["truncated"] is True
    assert len(data["items"]) == 50


def test_cross_user_search_isolation(tagged_user, u2):
    # u2 searching for "apple" (user A's term) → 0
    r = u2["s"].get(f"{BASE_URL}/api/search", params={"q": "apple"}, timeout=15)
    assert r.status_code == 200
    assert r.json()["items"] == []
    # tag-only search for a tag that u2 does not have
    r2 = u2["s"].get(f"{BASE_URL}/api/search", params={"tags": "work"}, timeout=15)
    assert r2.status_code == 200
    assert r2.json()["items"] == []
