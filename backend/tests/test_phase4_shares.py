"""NoteVault Phase 4 tests: view-only public share links."""
import os
import time
import uuid
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
                break

DEMO_EMAIL = "demo@notevault.app"
DEMO_PASSWORD = "Demo1234!"


# ---------- Fixtures ----------
@pytest.fixture(scope="module")
def sess_a():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    return s


@pytest.fixture(scope="module")
def sess_b():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    email = f"phase4_b_{uuid.uuid4().hex[:8]}@notevault.example.com"
    r = s.post(f"{BASE_URL}/api/auth/register", json={
        "email": email, "password": "Testpass1", "display_name": "User B"
    })
    assert r.status_code == 201, r.text
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    return s


@pytest.fixture
def note_a(sess_a):
    r = sess_a.post(f"{BASE_URL}/api/notes", json={
        "title": "TEST_share_" + uuid.uuid4().hex[:6],
        "body": "# Hello\n\nBody text",
        "tags": ["work", "share"]
    })
    assert r.status_code == 201, r.text
    nid = r.json()["id"]
    yield nid
    # Cleanup: soft + permanent delete
    sess_a.delete(f"{BASE_URL}/api/notes/{nid}")
    sess_a.delete(f"{BASE_URL}/api/notes/{nid}/permanent")


# ---------- OpenAPI ----------
def test_openapi_has_share_routes(sess_a):
    r = requests.get(f"{BASE_URL}/api/openapi.json", timeout=15)
    assert r.status_code == 200
    paths = r.json()["paths"]
    for p in ["/api/notes/{note_id}/shares", "/api/shares/{share_id}", "/api/public/shares/{token}"]:
        assert p in paths, f"missing {p}"
    # ShareCreate schema
    schemas = r.json().get("components", {}).get("schemas", {})
    assert "ShareCreate" in schemas
    sc = schemas["ShareCreate"]["properties"]["expires_in"]
    # Literal → enum
    enum_vals = sc.get("enum") or (sc.get("allOf", [{}])[0].get("enum")) or []
    # Look for enum in oneOf/allOf
    if not enum_vals:
        import json as _j
        assert "24h" in _j.dumps(sc)
        assert "7d" in _j.dumps(sc)
    else:
        assert set(enum_vals) == {"24h", "7d", "30d", "never"}


# ---------- Create ----------
def test_create_share_7d(sess_a, note_a):
    r = sess_a.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "7d"})
    assert r.status_code == 201, r.text
    d = r.json()
    for k in ("id", "token", "url", "expires_at", "created_at"):
        assert k in d
    assert d["url"].endswith(f"/s/{d['token']}")
    assert d["url"].startswith("https://note-auth-demo.preview.emergentagent.com")
    assert 40 <= len(d["token"]) <= 50
    assert d["expires_at"] is not None


def test_create_share_never(sess_a, note_a):
    r = sess_a.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "never"})
    assert r.status_code == 201
    assert r.json()["expires_at"] is None


def test_create_share_invalid_expires(sess_a, note_a):
    r = sess_a.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "999y"})
    assert r.status_code in (400, 422)


def test_create_share_cross_user_404(sess_a, sess_b, note_a):
    r = sess_b.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "24h"})
    assert r.status_code == 404


# ---------- List ----------
def test_list_shares_sorted_no_token_leak(sess_a, note_a):
    sess_a.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "24h"})
    time.sleep(0.05)
    sess_a.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "7d"})
    r = sess_a.get(f"{BASE_URL}/api/notes/{note_a}/shares")
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) >= 2
    # Sort desc by created_at
    for i in range(len(rows) - 1):
        assert rows[i]["created_at"] >= rows[i + 1]["created_at"]
    for row in rows:
        for k in ("id", "created_at", "expires_at", "revoked_at", "last_accessed_at", "access_count", "status"):
            assert k in row
        assert row["status"] in ("active", "expired", "revoked")
        assert "token" not in row
        assert "token_hash" not in row


def test_list_cross_user_404(sess_b, note_a):
    r = sess_b.get(f"{BASE_URL}/api/notes/{note_a}/shares")
    assert r.status_code == 404


# ---------- Public read ----------
def test_public_read_success_and_access_count(sess_a, note_a):
    c = sess_a.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "7d"})
    token = c.json()["token"]
    sid = c.json()["id"]

    # Access count before
    rows = sess_a.get(f"{BASE_URL}/api/notes/{note_a}/shares").json()
    before = next(r for r in rows if r["id"] == sid)["access_count"]

    r = requests.get(f"{BASE_URL}/api/public/shares/{token}")
    assert r.status_code == 200
    d = r.json()
    assert "note" in d and "owner_display_name" in d
    note = d["note"]
    assert set(note.keys()) == {"title", "body", "tags", "updated_at"}
    # No leaks
    import json as _j
    payload = _j.dumps(d)
    assert '"id"' not in payload
    assert '"folder_id"' not in payload
    assert '"user_id"' not in payload
    assert '"token"' not in payload
    assert '"token_hash"' not in payload

    # Access count bumps (async fire-and-forget). Poll briefly.
    for _ in range(10):
        time.sleep(0.2)
        rows2 = sess_a.get(f"{BASE_URL}/api/notes/{note_a}/shares").json()
        after = next(r for r in rows2 if r["id"] == sid)["access_count"]
        if after >= before + 1:
            break
    assert after >= before + 1, f"access_count did not increment {before}->{after}"


def test_public_unknown_token_404():
    r = requests.get(f"{BASE_URL}/api/public/shares/nonexistent_token_xyz")
    assert r.status_code == 404


# ---------- Revoke ----------
def test_revoke_flow(sess_a, note_a):
    c = sess_a.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "24h"})
    sid = c.json()["id"]
    token = c.json()["token"]

    r = sess_a.delete(f"{BASE_URL}/api/shares/{sid}")
    assert r.status_code == 204

    rows = sess_a.get(f"{BASE_URL}/api/notes/{note_a}/shares").json()
    row = next(r for r in rows if r["id"] == sid)
    assert row["status"] == "revoked"
    assert row["revoked_at"]

    # Post-audit (BUG-11): revoked share returns uniform 404 with a generic
    # message, no `code` field. Distinguishing revoked-vs-missing to unauth
    # callers was an oracle we deliberately closed.
    pr = requests.get(f"{BASE_URL}/api/public/shares/{token}")
    assert pr.status_code == 404
    body = pr.json()
    assert body.get("detail") == "This shared note isn't available."
    assert "code" not in body

    # Idempotent
    r2 = sess_a.delete(f"{BASE_URL}/api/shares/{sid}")
    assert r2.status_code == 204


def test_revoke_cross_user_404(sess_a, sess_b, note_a):
    c = sess_a.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "24h"})
    sid = c.json()["id"]
    r = sess_b.delete(f"{BASE_URL}/api/shares/{sid}")
    assert r.status_code == 404


# ---------- Expired share returns uniform 404 ----------
def test_expired_share_returns_uniform_404(sess_a, note_a):
    """Post-V2: NOTEVAULT_DEBUG=0 in production, so the ?expire_now=1 seam is
    a no-op. We simulate an expired share by directly setting expires_at into
    the past via the MongoDB driver.
    """
    r = sess_a.post(f"{BASE_URL}/api/notes/{note_a}/shares", json={"expires_in": "24h"})
    assert r.status_code == 201
    token = r.json()["token"]
    sid = r.json()["id"]

    # Force expiration
    from datetime import datetime, timezone, timedelta
    from bson import ObjectId
    from pymongo import MongoClient
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    client[os.environ.get("DB_NAME", "notevault")].share_links.update_one(
        {"_id": ObjectId(sid)}, {"$set": {"expires_at": past}}
    )
    client.close()

    # BUG-11 V2: expired share is indistinguishable from missing/revoked.
    pr = requests.get(f"{BASE_URL}/api/public/shares/{token}")
    assert pr.status_code == 404
    body = pr.json()
    assert body.get("detail") == "This shared note isn't available."
    assert "code" not in body


# ---------- Note lifecycle ----------
def test_soft_delete_note_unavailable_then_restore(sess_a):
    r = sess_a.post(f"{BASE_URL}/api/notes", json={"title": "TEST_lifecycle", "body": "x"})
    nid = r.json()["id"]
    tok = sess_a.post(f"{BASE_URL}/api/notes/{nid}/shares", json={"expires_in": "24h"}).json()["token"]

    sess_a.delete(f"{BASE_URL}/api/notes/{nid}")  # soft-delete
    # Post-audit (BUG-11): note-unavailable is folded into the uniform 404.
    pr = requests.get(f"{BASE_URL}/api/public/shares/{tok}")
    assert pr.status_code == 404
    body = pr.json()
    assert body.get("detail") == "This shared note isn't available."
    assert "code" not in body

    # Restore
    rr = sess_a.post(f"{BASE_URL}/api/notes/{nid}/restore")
    assert rr.status_code == 200
    pr2 = requests.get(f"{BASE_URL}/api/public/shares/{tok}")
    assert pr2.status_code == 200

    # cleanup
    sess_a.delete(f"{BASE_URL}/api/notes/{nid}")
    sess_a.delete(f"{BASE_URL}/api/notes/{nid}/permanent")


def test_hard_delete_cascades_share(sess_a):
    r = sess_a.post(f"{BASE_URL}/api/notes", json={"title": "TEST_hard", "body": "x"})
    nid = r.json()["id"]
    tok = sess_a.post(f"{BASE_URL}/api/notes/{nid}/shares", json={"expires_in": "24h"}).json()["token"]

    sess_a.delete(f"{BASE_URL}/api/notes/{nid}")
    hd = sess_a.delete(f"{BASE_URL}/api/notes/{nid}/permanent")
    assert hd.status_code == 204
    pr = requests.get(f"{BASE_URL}/api/public/shares/{tok}")
    assert pr.status_code == 404


def test_trash_empty_cascades_share(sess_a):
    r = sess_a.post(f"{BASE_URL}/api/notes", json={"title": "TEST_trashempty", "body": "x"})
    nid = r.json()["id"]
    tok = sess_a.post(f"{BASE_URL}/api/notes/{nid}/shares", json={"expires_in": "24h"}).json()["token"]

    sess_a.delete(f"{BASE_URL}/api/notes/{nid}")
    te = sess_a.post(f"{BASE_URL}/api/trash/empty")
    assert te.status_code in (200, 204)
    pr = requests.get(f"{BASE_URL}/api/public/shares/{tok}")
    assert pr.status_code == 404


# ---------- has_active_share on note list ----------
def test_notes_list_has_active_share(sess_a):
    r = sess_a.post(f"{BASE_URL}/api/notes", json={"title": "TEST_has_active", "body": "x"})
    nid = r.json()["id"]
    try:
        rows = sess_a.get(f"{BASE_URL}/api/notes").json()
        row = next(x for x in rows["items"] if x["id"] == nid) if isinstance(rows, dict) and "items" in rows else next(x for x in rows if x["id"] == nid)
        assert row["has_active_share"] is False

        c = sess_a.post(f"{BASE_URL}/api/notes/{nid}/shares", json={"expires_in": "24h"})
        sid = c.json()["id"]
        rows2 = sess_a.get(f"{BASE_URL}/api/notes").json()
        row2 = next(x for x in (rows2.get("items", rows2) if isinstance(rows2, dict) else rows2) if x["id"] == nid)
        assert row2["has_active_share"] is True

        # Revoke → false
        sess_a.delete(f"{BASE_URL}/api/shares/{sid}")
        rows3 = sess_a.get(f"{BASE_URL}/api/notes").json()
        row3 = next(x for x in (rows3.get("items", rows3) if isinstance(rows3, dict) else rows3) if x["id"] == nid)
        assert row3["has_active_share"] is False
    finally:
        sess_a.delete(f"{BASE_URL}/api/notes/{nid}")
        sess_a.delete(f"{BASE_URL}/api/notes/{nid}/permanent")
