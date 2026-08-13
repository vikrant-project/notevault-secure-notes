"""NoteVault Phase 2 backend tests: folders, notes, trash + cross-user isolation.

Uses the public REACT_APP_BACKEND_URL for most tests. For the 1MB body size
boundary test, hits localhost:8001 directly to bypass CDN edge limits.
"""
import os
import uuid
import time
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
LOCAL_URL = "http://localhost:8001"


def _mkuser(sess):
    """Register a fresh user and return (email, token, sess-with-auth)."""
    email = f"tester_{uuid.uuid4().hex[:10]}@example.com"
    r = sess.post(f"{BASE_URL}/api/auth/register", json={
        "email": email, "password": "Passw0rd!", "display_name": "T"
    }, timeout=15)
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    return email, token, s


@pytest.fixture(scope="module")
def base_sess():
    return requests.Session()


@pytest.fixture(scope="module")
def u1(base_sess):
    email, token, s = _mkuser(base_sess)
    return {"email": email, "token": token, "s": s}


@pytest.fixture(scope="module")
def u2(base_sess):
    email, token, s = _mkuser(base_sess)
    return {"email": email, "token": token, "s": s}


# ------------------- OpenAPI -------------------
def test_openapi_lists_phase2_routes(base_sess):
    r = base_sess.get(f"{BASE_URL}/api/openapi.json", timeout=15)
    assert r.status_code == 200
    paths = r.json().get("paths", {})
    for p in [
        "/api/folders", "/api/folders/{folder_id}", "/api/folders/{folder_id}/restore",
        "/api/notes", "/api/notes/{note_id}", "/api/notes/{note_id}/restore",
        "/api/notes/{note_id}/permanent",
        "/api/trash", "/api/trash/empty",
    ]:
        assert p in paths, f"missing {p} in openapi"


# ------------------- Folders CRUD basics -------------------
def test_fresh_user_empty_folders(u1):
    r = u1["s"].get(f"{BASE_URL}/api/folders", timeout=15)
    assert r.status_code == 200
    assert r.json() == []


def test_create_root_folder(u1):
    r = u1["s"].post(f"{BASE_URL}/api/folders", json={"name": "Root1"}, timeout=15)
    assert r.status_code == 201
    d = r.json()
    assert d["name"] == "Root1"
    assert d["depth"] == 0
    assert d["parent_id"] is None
    assert d["deleted_at"] is None
    u1["root1_id"] = d["id"]


def test_whitespace_name_400(u1):
    r = u1["s"].post(f"{BASE_URL}/api/folders", json={"name": "   "}, timeout=15)
    assert r.status_code == 400


def test_patch_empty_name_400(u1):
    r = u1["s"].post(f"{BASE_URL}/api/folders", json={"name": "toRename"}, timeout=15)
    fid = r.json()["id"]
    r2 = u1["s"].patch(f"{BASE_URL}/api/folders/{fid}", json={"name": "   "}, timeout=15)
    assert r2.status_code == 400


# ------------------- Depth cap -------------------
@pytest.fixture(scope="module")
def chain(u1):
    """Build A>B>C>D>E for u1. Returns dict of ids."""
    ids = {}
    parent = None
    for name in ["A", "B", "C", "D", "E"]:
        payload = {"name": name}
        if parent:
            payload["parent_id"] = parent
        r = u1["s"].post(f"{BASE_URL}/api/folders", json=payload, timeout=15)
        assert r.status_code == 201, r.text
        ids[name] = r.json()["id"]
        assert r.json()["depth"] == len(ids) - 1
        parent = ids[name]
    return ids


def test_max_depth_reject(u1, chain):
    r = u1["s"].post(f"{BASE_URL}/api/folders",
                     json={"name": "F", "parent_id": chain["E"]}, timeout=15)
    assert r.status_code == 400
    body = r.json()
    assert body.get("code") == "MAX_DEPTH"


# ------------------- Cycle detection -------------------
def test_move_to_self_cycle(u1, chain):
    r = u1["s"].patch(f"{BASE_URL}/api/folders/{chain['A']}",
                      json={"parent_id": chain["A"]}, timeout=15)
    assert r.status_code == 400
    assert r.json().get("code") == "CYCLE"


def test_move_to_descendant_cycle(u1, chain):
    r = u1["s"].patch(f"{BASE_URL}/api/folders/{chain['A']}",
                      json={"parent_id": chain["D"]}, timeout=15)
    assert r.status_code == 400
    assert r.json().get("code") == "CYCLE"


# ------------------- Move depth cap -------------------
def test_move_would_exceed_depth(u1, chain):
    """Build X>Y>Z>W (0..3). Move X under B (depth 1) => subtree deepest = 5 > MAX_DEPTH."""
    s = u1["s"]
    x = s.post(f"{BASE_URL}/api/folders", json={"name": "X"}, timeout=15).json()
    y = s.post(f"{BASE_URL}/api/folders", json={"name": "Y", "parent_id": x["id"]}, timeout=15).json()
    z = s.post(f"{BASE_URL}/api/folders", json={"name": "Z", "parent_id": y["id"]}, timeout=15).json()
    w = s.post(f"{BASE_URL}/api/folders", json={"name": "W", "parent_id": z["id"]}, timeout=15).json()
    assert w["depth"] == 3

    r = s.patch(f"{BASE_URL}/api/folders/{x['id']}",
                json={"parent_id": chain["B"]}, timeout=15)
    assert r.status_code == 400
    assert r.json().get("code") == "MAX_DEPTH"

    # Move X to root (no-op) works
    r2 = s.patch(f"{BASE_URL}/api/folders/{x['id']}", json={"parent_id": None}, timeout=15)
    assert r2.status_code == 200
    assert r2.json()["parent_id"] is None
    assert r2.json()["depth"] == 0


# ------------------- Cascade delete + restore -------------------
def test_cascade_delete_and_restore(u1, chain):
    s = u1["s"]
    # Add a note under C
    note = s.post(f"{BASE_URL}/api/notes",
                  json={"folder_id": chain["C"], "title": "under-c", "body": "hi"},
                  timeout=15).json()
    note_id = note["id"]

    # DELETE B (cascades C,D,E and note)
    r = s.delete(f"{BASE_URL}/api/folders/{chain['B']}", timeout=15)
    assert r.status_code == 204

    # Live folders no longer contain B..E
    live = s.get(f"{BASE_URL}/api/folders", timeout=15).json()
    live_ids = {f["id"] for f in live}
    for k in ["B", "C", "D", "E"]:
        assert chain[k] not in live_ids
    assert chain["A"] in live_ids

    # Notes under C empty
    r2 = s.get(f"{BASE_URL}/api/notes", params={"folder_id": chain["C"]}, timeout=15)
    assert r2.status_code == 200
    assert r2.json() == []

    # Trash: only B at top-level; note is nested (its folder C is deleted) → not top
    tr = s.get(f"{BASE_URL}/api/trash", timeout=15).json()
    top_folder_ids = {f["id"] for f in tr["folders"]}
    assert chain["B"] in top_folder_ids
    for k in ["C", "D", "E"]:
        assert chain[k] not in top_folder_ids
    top_note_ids = {n["id"] for n in tr["notes"]}
    assert note_id not in top_note_ids  # nested under deleted folder

    # Restore B → B,C,D,E and note come back
    rr = s.post(f"{BASE_URL}/api/folders/{chain['B']}/restore", timeout=15)
    assert rr.status_code == 200

    live2 = s.get(f"{BASE_URL}/api/folders", timeout=15).json()
    live2_map = {f["id"]: f for f in live2}
    for k, expected_depth in [("A", 0), ("B", 1), ("C", 2), ("D", 3), ("E", 4)]:
        assert chain[k] in live2_map
        assert live2_map[chain[k]]["depth"] == expected_depth

    # Note restored
    nget = s.get(f"{BASE_URL}/api/notes/{note_id}", timeout=15)
    assert nget.status_code == 200


# ------------------- Notes CRUD -------------------
def test_note_crud_end_to_end(u1):
    s = u1["s"]
    # Create a fresh folder for this
    f = s.post(f"{BASE_URL}/api/folders", json={"name": "notes-folder"}, timeout=15).json()
    fid = f["id"]

    # Create note
    r = s.post(f"{BASE_URL}/api/notes",
               json={"folder_id": fid, "title": "Hello", "body": "line1\nline2  world"},
               timeout=15)
    assert r.status_code == 201
    n = r.json()
    assert n["title"] == "Hello"
    assert n["body"] == "line1\nline2  world"
    nid = n["id"]

    # GET single
    g = s.get(f"{BASE_URL}/api/notes/{nid}", timeout=15)
    assert g.status_code == 200
    assert g.json()["body"] == "line1\nline2  world"

    # PATCH title/body
    p = s.patch(f"{BASE_URL}/api/notes/{nid}",
                json={"title": "H2", "body": "new body"}, timeout=15)
    assert p.status_code == 200
    assert p.json()["title"] == "H2"
    assert p.json()["body"] == "new body"

    # List returns snippet, no body, sorted by updated_at desc
    time.sleep(0.05)
    n2 = s.post(f"{BASE_URL}/api/notes",
                json={"folder_id": fid, "title": "second", "body": "b2"}, timeout=15).json()
    lst = s.get(f"{BASE_URL}/api/notes", params={"folder_id": fid}, timeout=15).json()
    assert isinstance(lst, list) and len(lst) == 2
    assert lst[0]["id"] == n2["id"]  # latest first
    for row in lst:
        assert "snippet" in row
        assert "body" not in row
        assert len(row["snippet"]) <= 140


def test_note_title_too_long(u1):
    s = u1["s"]
    r = s.post(f"{BASE_URL}/api/notes", json={"title": "T", "body": ""}, timeout=15)
    assert r.status_code == 201
    nid = r.json()["id"]
    big = "x" * 201
    p = s.patch(f"{BASE_URL}/api/notes/{nid}", json={"title": big}, timeout=15)
    assert p.status_code == 400


def test_note_body_size_limit_localhost(u1):
    """Body-size boundary must hit localhost directly."""
    token = u1["token"]
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    # Create note via localhost
    r = requests.post(f"{LOCAL_URL}/api/notes", json={"title": "big", "body": ""},
                      headers=headers, timeout=30)
    assert r.status_code == 201
    nid = r.json()["id"]
    # exactly 1MB → 200
    ok_body = "a" * (1024 * 1024)
    p = requests.patch(f"{LOCAL_URL}/api/notes/{nid}", json={"body": ok_body},
                       headers=headers, timeout=60)
    assert p.status_code == 200, p.text
    # 1MB + 1 → 400
    over = "a" * (1024 * 1024 + 1)
    p2 = requests.patch(f"{LOCAL_URL}/api/notes/{nid}", json={"body": over},
                        headers=headers, timeout=60)
    assert p2.status_code == 400
    assert "1 MB" in p2.json().get("detail", "")


def test_note_delete_restore_permanent(u1):
    s = u1["s"]
    n = s.post(f"{BASE_URL}/api/notes", json={"title": "tempn", "body": "x"}, timeout=15).json()
    nid = n["id"]

    # permanent on live note → 409
    r0 = s.delete(f"{BASE_URL}/api/notes/{nid}/permanent", timeout=15)
    assert r0.status_code == 409

    # Soft delete
    r1 = s.delete(f"{BASE_URL}/api/notes/{nid}", timeout=15)
    assert r1.status_code == 204

    # GET → 404 for soft-deleted
    assert s.get(f"{BASE_URL}/api/notes/{nid}", timeout=15).status_code == 404

    # Restore
    r2 = s.post(f"{BASE_URL}/api/notes/{nid}/restore", timeout=15)
    assert r2.status_code == 200
    assert r2.json()["deleted_at"] is None

    # Soft delete again + permanent
    s.delete(f"{BASE_URL}/api/notes/{nid}", timeout=15)
    r3 = s.delete(f"{BASE_URL}/api/notes/{nid}/permanent", timeout=15)
    assert r3.status_code == 204
    # 404 after
    assert s.get(f"{BASE_URL}/api/notes/{nid}", timeout=15).status_code == 404


def test_note_restore_reparents_when_folder_deleted(u1):
    s = u1["s"]
    f = s.post(f"{BASE_URL}/api/folders", json={"name": "toremove"}, timeout=15).json()
    n = s.post(f"{BASE_URL}/api/notes",
               json={"folder_id": f["id"], "title": "inside", "body": ""}, timeout=15).json()
    # Soft-delete note first
    s.delete(f"{BASE_URL}/api/notes/{n['id']}", timeout=15)
    # Now delete the folder (cascades already-deleted note? note is orphan)
    s.delete(f"{BASE_URL}/api/folders/{f['id']}", timeout=15)
    # Restore note: since folder is deleted, folder_id should be null
    r = s.post(f"{BASE_URL}/api/notes/{n['id']}/restore", timeout=15)
    assert r.status_code == 200
    assert r.json()["folder_id"] is None


# ------------------- Cross-user isolation -------------------
def test_cross_user_404(u1, u2):
    # u1 creates folder + note
    f = u1["s"].post(f"{BASE_URL}/api/folders", json={"name": "u1f"}, timeout=15).json()
    n = u1["s"].post(f"{BASE_URL}/api/notes",
                     json={"folder_id": f["id"], "title": "u1n", "body": ""}, timeout=15).json()

    # u2 tries various ops → all 404
    assert u2["s"].patch(f"{BASE_URL}/api/folders/{f['id']}", json={"name": "x"}, timeout=15).status_code == 404
    assert u2["s"].delete(f"{BASE_URL}/api/folders/{f['id']}", timeout=15).status_code == 404
    assert u2["s"].post(f"{BASE_URL}/api/folders/{f['id']}/restore", timeout=15).status_code == 404
    assert u2["s"].get(f"{BASE_URL}/api/notes/{n['id']}", timeout=15).status_code == 404
    assert u2["s"].patch(f"{BASE_URL}/api/notes/{n['id']}", json={"title": "x"}, timeout=15).status_code == 404
    assert u2["s"].delete(f"{BASE_URL}/api/notes/{n['id']}", timeout=15).status_code == 404


# ------------------- Empty trash -------------------
def test_empty_trash_hard_deletes(base_sess):
    email, token, s = _mkuser(base_sess)
    # Create folder + note, delete both
    f = s.post(f"{BASE_URL}/api/folders", json={"name": "e"}, timeout=15).json()
    n = s.post(f"{BASE_URL}/api/notes",
               json={"folder_id": f["id"], "title": "x", "body": ""}, timeout=15).json()
    s.delete(f"{BASE_URL}/api/notes/{n['id']}", timeout=15)
    s.delete(f"{BASE_URL}/api/folders/{f['id']}", timeout=15)

    tr = s.get(f"{BASE_URL}/api/trash", timeout=15).json()
    assert len(tr["folders"]) >= 1

    r = s.post(f"{BASE_URL}/api/trash/empty", timeout=15)
    assert r.status_code == 204

    tr2 = s.get(f"{BASE_URL}/api/trash", timeout=15).json()
    assert tr2 == {"folders": [], "notes": []}

    # Purged note → 404
    assert s.get(f"{BASE_URL}/api/notes/{n['id']}", timeout=15).status_code == 404


# ------------------- Phase 1 regression sanity -------------------
def test_phase1_health_login_me_regression(base_sess):
    assert base_sess.get(f"{BASE_URL}/api/health", timeout=15).status_code == 200
    r = base_sess.post(f"{BASE_URL}/api/auth/login",
                       json={"email": "demo@notevault.app", "password": "Demo1234!"}, timeout=15)
    assert r.status_code == 200
    tok = r.json()["token"]
    me = base_sess.get(f"{BASE_URL}/api/auth/me",
                       headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    assert me.status_code == 200
    assert me.json()["email"] == "demo@notevault.app"
    assert me.json().get("is_demo") is True
