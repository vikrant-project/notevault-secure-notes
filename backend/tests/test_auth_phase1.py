"""NoteVault Phase 1 backend tests: health, openapi, register/login/me."""
import os
import uuid
import requests
import pytest

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") if os.environ.get("REACT_APP_BACKEND_URL") else None
if not BASE_URL:
    # Fallback: read from frontend/.env
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
                break

DEMO_EMAIL = "demo@notevault.app"
DEMO_PASSWORD = "Demo1234!"


@pytest.fixture(scope="session")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


# --- Health ---
def test_health(s):
    r = s.get(f"{BASE_URL}/api/health", timeout=15)
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


# --- OpenAPI ---
def test_openapi_lists_routes(s):
    r = s.get(f"{BASE_URL}/api/openapi.json", timeout=15)
    assert r.status_code == 200
    paths = r.json().get("paths", {})
    for p in ["/api/auth/register", "/api/auth/login", "/api/auth/me", "/api/health"]:
        assert p in paths, f"missing {p} in openapi paths"


# --- Register happy path ---
def test_register_success(s):
    email = f"test_{uuid.uuid4().hex[:8]}@notevault.example.com"
    r = s.post(f"{BASE_URL}/api/auth/register", json={
        "email": email, "password": "Testpass1", "display_name": "Test User"
    })
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["token"]
    u = data["user"]
    assert u["email"] == email.lower()
    assert u["display_name"] == "Test User"
    assert u["is_demo"] is False
    assert "id" in u and "created_at" in u


def test_register_duplicate_returns_generic_400(s):
    """Post-audit (BUG-05): duplicate emails are neutralized to a generic 400.
    The former 409 leaked account-existence to unauthenticated callers.
    """
    r = s.post(f"{BASE_URL}/api/auth/register", json={
        "email": DEMO_EMAIL, "password": "Something1", "display_name": "Dup"
    })
    assert r.status_code == 400
    body = r.json()
    assert "detail" in body
    # Response must NOT hint that the email is the reason for the failure.
    assert "email" not in body["detail"].lower()
    assert "exist" not in body["detail"].lower()


@pytest.mark.parametrize("password", ["short1", "nodigitsss", "12345678"])
def test_register_weak_password_400(s, password):
    r = s.post(f"{BASE_URL}/api/auth/register", json={
        "email": f"weak_{uuid.uuid4().hex[:6]}@x.com",
        "password": password,
        "display_name": "Weak",
    })
    assert r.status_code == 400, f"pw={password} got {r.status_code}: {r.text}"
    assert "detail" in r.json()


def test_register_bad_email_400(s):
    r = s.post(f"{BASE_URL}/api/auth/register", json={
        "email": "notanemail", "password": "Testpass1", "display_name": "BadEmail"
    })
    assert r.status_code == 400
    assert "detail" in r.json()


def test_register_empty_display_name_400(s):
    r = s.post(f"{BASE_URL}/api/auth/register", json={
        "email": f"emptyname_{uuid.uuid4().hex[:6]}@x.com",
        "password": "Testpass1",
        "display_name": "   ",
    })
    assert r.status_code == 400


def test_register_oversized_display_name_400(s):
    r = s.post(f"{BASE_URL}/api/auth/register", json={
        "email": f"bigname_{uuid.uuid4().hex[:6]}@x.com",
        "password": "Testpass1",
        "display_name": "x" * 200,
    })
    assert r.status_code == 400


# --- Login ---
def test_login_demo_success(s):
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["token"]
    assert data["user"]["is_demo"] is True
    assert data["user"]["email"] == DEMO_EMAIL


def test_login_wrong_password_401(s):
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": DEMO_EMAIL, "password": "wrongpass1"})
    assert r.status_code == 401


def test_login_unknown_email_401(s):
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": "nobody@nowhere.example.com", "password": "Testpass1"})
    assert r.status_code == 401


# --- /me ---
def test_me_success(s):
    login = s.post(f"{BASE_URL}/api/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD})
    token = login.json()["token"]
    r = s.get(f"{BASE_URL}/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    u = r.json()
    assert u["email"] == DEMO_EMAIL
    assert u["is_demo"] is True


def test_me_no_header_401(s):
    # Use fresh session to avoid Authorization header leaking
    r = requests.get(f"{BASE_URL}/api/auth/me")
    assert r.status_code == 401


def test_me_invalid_token_401(s):
    r = requests.get(f"{BASE_URL}/api/auth/me", headers={"Authorization": "Bearer garbage.token.value"})
    assert r.status_code == 401


def test_me_expired_style_bad_signature_401(s):
    # Token signed with a different secret → invalid signature → 401
    import jwt as pyjwt
    from datetime import datetime, timezone, timedelta
    tok = pyjwt.encode(
        {"sub": "507f1f77bcf86cd799439011",
         "iat": int(datetime.now(timezone.utc).timestamp()),
         "exp": int((datetime.now(timezone.utc) - timedelta(days=1)).timestamp())},
        "wrong-secret", algorithm="HS256"
    )
    r = requests.get(f"{BASE_URL}/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 401
