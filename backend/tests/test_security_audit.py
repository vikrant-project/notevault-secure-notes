"""Phase 4 security audit remediation tests (BUG-01..BUG-11).

Uses BOTH:
- Ingress URL (REACT_APP_BACKEND_URL) for functional tests where CORS/ingress
  headers don't interfere.
- Direct http://localhost:8001 for CORS + security-header assertions (the
  ingress adds `Access-Control-Allow-Origin: *` on top of app responses).
"""
import os
import subprocess
import time
import uuid

import bcrypt
import pytest
import requests
from pymongo import MongoClient

INGRESS = os.environ.get("REACT_APP_BACKEND_URL", "https://note-auth-demo.preview.emergentagent.com").rstrip("/")
DIRECT = "http://localhost:8001"

DEMO_EMAIL = "demo@notevault.app"
DEMO_PASSWORD = "Demo1234!"

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "notevault")


def restart_backend():
    subprocess.run(["sudo", "supervisorctl", "restart", "backend"], check=False, capture_output=True)
    # wait for readiness
    for _ in range(30):
        try:
            r = requests.get(f"{DIRECT}/api/health", timeout=2)
            if r.status_code == 200:
                time.sleep(0.5)
                return
        except requests.RequestException:
            pass
        time.sleep(0.5)


@pytest.fixture(scope="module", autouse=True)
def _fresh_backend():
    restart_backend()
    yield


def _demo_login():
    r = requests.post(f"{INGRESS}/api/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}, timeout=10)
    assert r.status_code == 200, r.text
    return r.json()["token"]


# ---------------- BUG-01 rate limits ----------------

class TestBUG01RateLimits:
    def test_login_per_ip_10_per_min(self):
        restart_backend()
        codes = []
        for i in range(11):
            r = requests.post(
                f"{DIRECT}/api/auth/login",
                json={"email": f"nobody_{i}_{uuid.uuid4().hex[:6]}@x.example", "password": "Whatever1"},
                timeout=5,
            )
            codes.append(r.status_code)
        assert codes[:10] == [401] * 10, codes
        assert codes[10] == 429, codes
        # need Retry-After
        r_last = requests.post(
            f"{DIRECT}/api/auth/login",
            json={"email": f"nobody_final_{uuid.uuid4().hex[:6]}@x.example", "password": "Whatever1"},
            timeout=5,
        )
        assert r_last.status_code == 429
        assert "retry-after" in {k.lower() for k in r_last.headers.keys()}

    def test_register_per_ip_5_per_hour(self):
        restart_backend()
        codes = []
        for i in range(6):
            r = requests.post(
                f"{DIRECT}/api/auth/register",
                json={
                    "email": f"TEST_reg_{uuid.uuid4().hex[:8]}@example.com",
                    "password": "GoodPassword1",
                    "display_name": f"TEST_{i}",
                },
                timeout=5,
            )
            codes.append(r.status_code)
        assert codes[:5] == [201] * 5, codes
        assert codes[5] == 429, codes
        # cleanup
        _cleanup_test_users()

    def test_public_share_call_ok(self):
        r = requests.get(f"{DIRECT}/api/public/shares/bogus_token_xxx", timeout=5)
        # 404 or 429 both prove path is exercised; but 404 for bogus is expected
        assert r.status_code in (404, 429)


# ---------------- BUG-01 per-email lockout (V2: password-first) ----------------

class TestBUG01EmailLockoutV2:
    def test_wrong_password_locks_out_after_5_but_correct_password_still_wins(self):
        """V2 (NEW-01): the lockout must ONLY apply to wrong-password attempts.
        A user with the correct credential can never be DoS'd by third-party
        strike-ups. See /app/report/security_audit.md — BUG-01 V2 subsection.
        """
        restart_backend()
        # 5 wrong password attempts → 401 each
        for i in range(5):
            r = requests.post(
                f"{DIRECT}/api/auth/login",
                json={"email": DEMO_EMAIL, "password": "WrongPassword1"},
                timeout=5,
            )
            assert r.status_code == 401, (i, r.status_code, r.text)
        # 6th wrong → 429 (lockout kicked in)
        r6_wrong = requests.post(
            f"{DIRECT}/api/auth/login",
            json={"email": DEMO_EMAIL, "password": "WrongPassword1"},
            timeout=5,
        )
        assert r6_wrong.status_code == 429, r6_wrong.text
        assert "retry-after" in {k.lower() for k in r6_wrong.headers.keys()}

        # CORRECT password on 6th attempt → 200 (DoS is CLOSED).
        r6_right = requests.post(
            f"{DIRECT}/api/auth/login",
            json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD},
            timeout=5,
        )
        assert r6_right.status_code == 200, r6_right.text


# ---------------- BUG-02 JWT revocation ----------------

class TestBUG02JWTRevocation:
    def test_logout_denylists_token(self):
        restart_backend()
        token = _demo_login()
        h = {"Authorization": f"Bearer {token}"}
        r1 = requests.get(f"{INGRESS}/api/auth/me", headers=h, timeout=10)
        assert r1.status_code == 200
        r2 = requests.post(f"{INGRESS}/api/auth/logout", headers=h, timeout=10)
        assert r2.status_code == 204
        r3 = requests.get(f"{INGRESS}/api/auth/me", headers=h, timeout=10)
        assert r3.status_code == 401

    def test_logout_documented_in_openapi(self):
        r = requests.get(f"{INGRESS}/api/openapi.json", timeout=10)
        assert r.status_code == 200
        spec = r.json()
        assert "/api/auth/logout" in spec.get("paths", {})


# ---------------- BUG-03 CORS ----------------

class TestBUG03CORS:
    def test_cors_allowed_origin_echo(self):
        r = requests.get(
            f"{DIRECT}/api/health",
            headers={"Origin": "https://note-auth-demo.preview.emergentagent.com"},
            timeout=5,
        )
        hdrs = {k.lower(): v for k, v in r.headers.items()}
        assert hdrs.get("access-control-allow-origin") == "https://note-auth-demo.preview.emergentagent.com"
        assert hdrs.get("access-control-allow-credentials") == "true"

    def test_cors_rejects_evil_origin(self):
        r = requests.get(
            f"{DIRECT}/api/health",
            headers={"Origin": "https://evil.example.com"},
            timeout=5,
        )
        hdrs = {k.lower(): v for k, v in r.headers.items()}
        assert "access-control-allow-origin" not in hdrs, hdrs.get("access-control-allow-origin")

    def test_public_share_cors_wildcard(self):
        r = requests.get(
            f"{DIRECT}/api/public/shares/anything",
            headers={"Origin": "https://evil.example.com"},
            timeout=5,
        )
        hdrs = {k.lower(): v for k, v in r.headers.items()}
        assert hdrs.get("access-control-allow-origin") == "*"
        assert hdrs.get("access-control-allow-credentials") == "false"


# ---------------- BUG-04 debug seam gated (V2: NOTEVAULT_DEBUG=0 in prod) ----------------

class TestBUG04DebugSeam:
    def test_expire_now_debug_flag_silently_ignored_in_production(self):
        """V2 final state: NOTEVAULT_DEBUG=0, so ?expire_now=1 must be a no-op.
        expires_at should be in the FUTURE (168h for expires_in=7d), not the past.
        """
        restart_backend()
        token = _demo_login()
        h = {"Authorization": f"Bearer {token}"}
        n = requests.post(f"{INGRESS}/api/notes", headers=h, json={"title": "TEST_bug04", "body": ""}, timeout=10)
        assert n.status_code in (200, 201)
        note_id = n.json()["id"]
        r = requests.post(
            f"{INGRESS}/api/notes/{note_id}/shares?expire_now=1",
            headers=h,
            json={"expires_in": "7d"},
            timeout=10,
        )
        assert r.status_code == 201, r.text
        exp = r.json()["expires_at"]
        created = r.json()["created_at"]
        from datetime import datetime
        exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
        cr_dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
        # 7d default → 168h forward. If seam were honored we'd be in the past.
        hours_delta = (exp_dt - cr_dt).total_seconds() / 3600
        assert 167 <= hours_delta <= 169, f"expected ~168h, got {hours_delta:.2f}"


# ---------------- BUG-05 register enumeration ----------------

class TestBUG05RegisterEnumeration:
    def test_duplicate_email_returns_uniform_400(self):
        restart_backend()
        r = requests.post(
            f"{INGRESS}/api/auth/register",
            json={"email": DEMO_EMAIL, "password": "GoodPassword1", "display_name": "Someone"},
            timeout=10,
        )
        assert r.status_code == 400, r.text
        detail = r.json().get("detail", "")
        assert "couldn't create an account" in detail.lower() or "please check your input" in detail.lower()
        # must NOT reveal already-registered
        assert "already" not in detail.lower()
        assert "duplicate" not in detail.lower()


# ---------------- BUG-06 bcrypt fix + migration ----------------

class TestBUG06BcryptFix:
    def test_over_128_chars_rejected(self):
        restart_backend()
        r = requests.post(
            f"{INGRESS}/api/auth/register",
            json={"email": f"TEST_long_{uuid.uuid4().hex[:6]}@x.example", "password": "A" * 200, "display_name": "T"},
            timeout=10,
        )
        assert r.status_code == 400, r.text

    def test_73_char_password_survives_truncation(self):
        restart_backend()
        email = f"TEST_73_{uuid.uuid4().hex[:6]}@x.example"
        pw73 = "A" * 72 + "9"
        r = requests.post(
            f"{INGRESS}/api/auth/register",
            json={"email": email, "password": pw73, "display_name": "T"},
            timeout=10,
        )
        assert r.status_code == 201, r.text
        r_ok = requests.post(f"{INGRESS}/api/auth/login", json={"email": email, "password": pw73}, timeout=10)
        assert r_ok.status_code == 200, r_ok.text
        r_bad = requests.post(f"{INGRESS}/api/auth/login", json={"email": email, "password": "A" * 72}, timeout=10)
        assert r_bad.status_code == 401, r_bad.text
        _cleanup_test_users()

    def test_legacy_bcrypt_migration_on_login(self):
        restart_backend()
        client = MongoClient(MONGO_URL)
        users = client[DB_NAME].users
        email = f"test_legacy_{uuid.uuid4().hex[:6]}@x.example"
        legacy_pw = "LegacyPass1"
        legacy_hash = bcrypt.hashpw(legacy_pw.encode("utf-8"), bcrypt.gensalt(rounds=10)).decode("utf-8")
        users.insert_one({
            "email": email,
            "password_hash": legacy_hash,
            "display_name": "Legacy",
            "is_demo": False,
            "created_at": "2024-01-01T00:00:00+00:00",
        })
        try:
            r = requests.post(f"{INGRESS}/api/auth/login", json={"email": email, "password": legacy_pw}, timeout=10)
            assert r.status_code == 200, r.text
            # Verify migrated
            doc = users.find_one({"email": email})
            assert doc.get("password_scheme") == "bcrypt_sha256_v1"
            assert doc.get("password_hash") != legacy_hash
        finally:
            users.delete_one({"email": email})
            client.close()


# ---------------- BUG-07 rehype-sanitize (static) ----------------

class TestBUG07Sanitize:
    def test_markdown_imports_sanitize(self):
        with open("/app/frontend/src/components/workspace/Markdown.jsx") as f:
            src = f.read()
        assert "rehype-sanitize" in src
        assert "rehypeSanitize" in src
        # ordered before rehypeHighlight in REHYPE_PLUGINS
        s_idx = src.find("rehypeSanitize, SANITIZE_SCHEMA")
        h_idx = src.find("rehypeHighlight,")
        assert s_idx != -1 and h_idx != -1 and s_idx < h_idx
        # schema mentions hljs
        assert "hljs" in src
        # href protocol allowlist (blocks javascript:)
        assert '"http", "https", "mailto"' in src or "'http', 'https', 'mailto'" in src


# ---------------- BUG-08 demo wipe ----------------

class TestBUG08DemoWipe:
    def test_demo_data_wiped_on_restart(self):
        restart_backend()
        token = _demo_login()
        h = {"Authorization": f"Bearer {token}"}
        # create a folder and a note
        f_res = requests.post(f"{INGRESS}/api/folders", headers=h, json={"name": "TEST_bug08"}, timeout=10)
        assert f_res.status_code in (200, 201)
        n_res = requests.post(f"{INGRESS}/api/notes", headers=h, json={"title": "TEST_bug08", "body": "x"}, timeout=10)
        assert n_res.status_code in (200, 201)

        # restart
        restart_backend()
        token2 = _demo_login()
        h2 = {"Authorization": f"Bearer {token2}"}
        folders = requests.get(f"{INGRESS}/api/folders", headers=h2, timeout=10).json()
        notes = requests.get(f"{INGRESS}/api/notes", headers=h2, timeout=10).json()
        # response shape: folders and notes could be lists or {items}
        f_items = folders if isinstance(folders, list) else folders.get("items", [])
        n_items = notes if isinstance(notes, list) else notes.get("items", [])
        assert f_items == [], f_items
        assert n_items == [], n_items

        # grep log
        with open("/var/log/supervisor/backend.err.log") as f:
            log = f.read()
        assert "Demo data wiped:" in log


# ---------------- BUG-09 security headers ----------------

class TestBUG09SecurityHeaders:
    def test_all_required_headers_present(self):
        r = requests.get(f"{DIRECT}/api/health", timeout=5)
        h = {k.lower(): v for k, v in r.headers.items()}
        assert h.get("x-content-type-options") == "nosniff"
        assert h.get("x-frame-options") == "DENY"
        assert h.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert h.get("permissions-policy")
        assert h.get("strict-transport-security")
        assert h.get("cross-origin-opener-policy") == "same-origin"
        assert h.get("cross-origin-resource-policy") == "same-origin"
        csp = h.get("content-security-policy", "")
        assert "default-src 'none'" in csp
        assert "frame-ancestors 'none'" in csp
        assert "base-uri 'none'" in csp


# ---------------- BUG-10 share caps ----------------

class TestBUG10ShareCaps:
    def test_21st_share_rejected(self):
        restart_backend()
        token = _demo_login()
        h = {"Authorization": f"Bearer {token}"}
        n = requests.post(f"{INGRESS}/api/notes", headers=h, json={"title": "TEST_bug10", "body": ""}, timeout=10)
        note_id = n.json()["id"]
        for i in range(20):
            r = requests.post(f"{INGRESS}/api/notes/{note_id}/shares", headers=h, json={"expires_in": "never"}, timeout=10)
            assert r.status_code == 201, (i, r.text)
        r21 = requests.post(f"{INGRESS}/api/notes/{note_id}/shares", headers=h, json={"expires_in": "never"}, timeout=10)
        assert r21.status_code == 400, r21.text
        body = r21.json()
        assert body.get("code") == "TOO_MANY_ACTIVE_SHARES", body


# ---------------- BUG-11 uniform 404 public share ----------------

class TestBUG11Uniform404:
    def test_bogus_token(self):
        r = requests.get(f"{INGRESS}/api/public/shares/completely_bogus_token", timeout=10)
        assert r.status_code == 404, r.text
        assert r.json() == {"detail": "This shared note isn't available."}

    def test_revoked_share_same_404(self):
        restart_backend()
        token = _demo_login()
        h = {"Authorization": f"Bearer {token}"}
        n = requests.post(f"{INGRESS}/api/notes", headers=h, json={"title": "TEST_bug11", "body": "x"}, timeout=10)
        note_id = n.json()["id"]
        s = requests.post(f"{INGRESS}/api/notes/{note_id}/shares", headers=h, json={"expires_in": "never"}, timeout=10)
        share = s.json()
        raw = share["token"]
        sid = share["id"]
        # revoke
        rv = requests.delete(f"{INGRESS}/api/shares/{sid}", headers=h, timeout=10)
        assert rv.status_code == 204
        r = requests.get(f"{INGRESS}/api/public/shares/{raw}", timeout=10)
        assert r.status_code == 404, r.text
        assert r.json() == {"detail": "This shared note isn't available."}

    def test_frontend_publicshare_no_status_branching(self):
        with open("/app/frontend/src/pages/PublicShare.jsx") as f:
            src = f.read()
        # Should NOT branch on 410
        assert "410" not in src
        # Should NOT branch on internal share error codes
        for bad in ("REVOKED", "EXPIRED", "NOTE_UNAVAILABLE"):
            assert bad not in src, bad


# ---------------- Regression: phase 1-4 core flows ----------------

class TestRegression:
    def test_full_stack_flow(self):
        restart_backend()
        # Phase 1: register + login + /me
        email = f"TEST_reg_{uuid.uuid4().hex[:6]}@x.example"
        r = requests.post(
            f"{INGRESS}/api/auth/register",
            json={"email": email, "password": "GoodPassword1", "display_name": "T"},
            timeout=10,
        )
        assert r.status_code == 201
        tok = r.json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        assert requests.get(f"{INGRESS}/api/auth/me", headers=h, timeout=10).status_code == 200

        # Phase 2: folder + note CRUD
        f_res = requests.post(f"{INGRESS}/api/folders", headers=h, json={"name": "F1"}, timeout=10)
        assert f_res.status_code in (200, 201)
        fid = f_res.json()["id"]
        n_res = requests.post(f"{INGRESS}/api/notes", headers=h, json={"title": "N1", "body": "hi #tag1", "folder_id": fid, "tags": ["tag1"]}, timeout=10)
        assert n_res.status_code in (200, 201)
        nid = n_res.json()["id"]

        # Phase 3: tags + search
        tags = requests.get(f"{INGRESS}/api/tags", headers=h, timeout=10).json()
        assert any(t.get("name") == "tag1" for t in tags)
        srch = requests.get(f"{INGRESS}/api/search", headers=h, params={"q": "hi"}, timeout=10).json()
        assert srch.get("total_estimated", 0) >= 1 or len(srch.get("items", [])) >= 1

        # Phase 4: share
        s = requests.post(f"{INGRESS}/api/notes/{nid}/shares", headers=h, json={"expires_in": "24h"}, timeout=10)
        assert s.status_code == 201
        sid = s.json()["id"]
        lst = requests.get(f"{INGRESS}/api/notes/{nid}/shares", headers=h, timeout=10).json()
        assert any(x["id"] == sid for x in lst)
        rv = requests.delete(f"{INGRESS}/api/shares/{sid}", headers=h, timeout=10)
        assert rv.status_code == 204

        _cleanup_test_users()


def _cleanup_test_users():
    try:
        client = MongoClient(MONGO_URL)
        client[DB_NAME].users.delete_many({"email": {"$regex": "^(TEST_|test_)"}})
        client.close()
    except Exception:
        pass


# ============================================================
# V2 audit — new / re-tested behaviors
# ============================================================

# ---------------- NEW-02: Legacy JWTs rejected ----------------

class TestNEW02LegacyJWT:
    def test_legacy_jwt_without_jti_is_rejected(self):
        """A JWT signed with the CURRENT secret but missing the `jti` claim
        must be treated as legacy and rejected with TOKEN_LEGACY_REVOKED.
        """
        restart_backend()
        import jwt as pyjwt
        from datetime import datetime, timezone, timedelta

        # Read current JWT_SECRET
        secret = None
        with open("/app/backend/.env") as f:
            for line in f:
                if line.strip().startswith("JWT_SECRET="your_sanitized_secret_here"=", 1)[1].strip()
                    if v.startswith('"') and v.endswith('"'):
                        v = v[1:-1]
                    secret = v
                    break
        assert secret, ".env missing JWT_SECRET"

        # Get a real user id
        tok = _demo_login()
        me = requests.get(f"{INGRESS}/api/auth/me", headers={"Authorization": f"Bearer {tok}"}, timeout=10).json()
        uid = me["id"]

        # Mint legacy-shaped token (no jti, no tv)
        now = datetime.now(timezone.utc)
        legacy = pyjwt.encode(
            {"sub": uid, "iat": int(now.timestamp()), "exp": int((now + timedelta(days=1)).timestamp())},
            secret, algorithm="HS256",
        )
        r = requests.get(f"{INGRESS}/api/auth/me", headers={"Authorization": f"Bearer {legacy}"}, timeout=10)
        assert r.status_code == 401, r.text
        body = r.json()
        assert body.get("code") == "TOKEN_LEGACY_REVOKED", body


# ---------------- NEW-03: OriginEnforcementMiddleware ----------------

class TestNEW03OriginEnforcement:
    def test_disallowed_origin_credentialed_get_blocked(self):
        restart_backend()
        tok = _demo_login()
        r = requests.get(
            f"{DIRECT}/api/auth/me",
            headers={"Origin": "https://evil.attacker.com", "Authorization": f"Bearer {tok}"},
            timeout=5,
        )
        assert r.status_code == 403
        assert r.json().get("code") == "ORIGIN_BLOCKED"

    def test_disallowed_origin_state_change_blocked(self):
        tok = _demo_login()
        r = requests.post(
            f"{DIRECT}/api/notes",
            headers={
                "Origin": "https://evil.attacker.com",
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json",
            },
            json={"title": "pwn", "body": ""},
            timeout=5,
        )
        assert r.status_code == 403
        assert r.json().get("code") == "ORIGIN_BLOCKED"

    def test_allowlisted_origin_still_works(self):
        tok = _demo_login()
        r = requests.get(
            f"{DIRECT}/api/auth/me",
            headers={
                "Origin": "https://note-auth-demo.preview.emergentagent.com",
                "Authorization": f"Bearer {tok}",
            },
            timeout=5,
        )
        assert r.status_code == 200

    def test_same_origin_no_origin_header_allowed(self):
        tok = _demo_login()
        r = requests.get(f"{DIRECT}/api/auth/me", headers={"Authorization": f"Bearer {tok}"}, timeout=5)
        assert r.status_code == 200

    def test_public_share_carveout(self):
        # Public share GET must succeed from ANY origin
        r = requests.get(
            f"{DIRECT}/api/public/shares/bogus",
            headers={"Origin": "https://evil.attacker.com"},
            timeout=5,
        )
        assert r.status_code == 404  # bogus token
        assert r.json() == {"detail": "This shared note isn't available."}

    def test_sec_fetch_site_cross_site_blocked_even_when_origin_looks_ok(self):
        """The ingress in preview rewrites `Origin` to the cluster hostname (which
        matches our wildcard). Attacker traffic must be blocked by the primary
        `Sec-Fetch-Site` signal instead. Simulate by sending an already-allowlisted
        Origin along with cross-site Fetch Metadata — attacker cannot forge
        Sec-Fetch-Site from JS, but a curl can, so this proves the middleware
        actually consults the header.
        """
        tok = _demo_login()
        r = requests.post(
            f"{DIRECT}/api/notes",
            headers={
                # Simulate the ingress-rewritten origin — this SHOULD pass the
                # fallback Origin allowlist. But Sec-Fetch-Site tells the truth.
                "Origin": "https://note-auth-demo.cluster-12.preview.emergentcf.cloud",
                "Sec-Fetch-Site": "cross-site",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Dest": "empty",
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json",
            },
            json={"title": "cross-site-attacker", "body": ""},
            timeout=5,
        )
        assert r.status_code == 403, r.text
        assert r.json().get("code") == "ORIGIN_BLOCKED"

    def test_sec_fetch_site_same_origin_allowed(self):
        """The legitimate frontend fetch always carries `Sec-Fetch-Site:
        same-origin` — that must pass regardless of the (ingress-rewritten)
        Origin value.
        """
        tok = _demo_login()
        r = requests.post(
            f"{DIRECT}/api/notes",
            headers={
                "Origin": "https://note-auth-demo.cluster-12.preview.emergentcf.cloud",
                "Sec-Fetch-Site": "same-origin",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Dest": "empty",
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json",
            },
            json={"title": "legitimate-frontend", "body": ""},
            timeout=5,
        )
        assert r.status_code in (200, 201), r.text


# ---------------- DEEP-01: Title HTML strip ----------------

class TestDEEP01TitleStrip:
    def test_script_tag_stripped_from_title(self):
        restart_backend()
        tok = _demo_login()
        h = {"Authorization": f"Bearer {tok}"}
        r = requests.post(
            f"{INGRESS}/api/notes",
            headers=h,
            json={"title": "<script>alert('xss')</script>Safe", "body": "b"},
            timeout=10,
        )
        assert r.status_code in (200, 201)
        stored_title = r.json()["title"]
        assert "<script>" not in stored_title
        assert "</script>" not in stored_title
        # Retrieved via GET too
        nid = r.json()["id"]
        got = requests.get(f"{INGRESS}/api/notes/{nid}", headers=h, timeout=10).json()
        assert "<script>" not in got["title"]

    def test_img_onerror_stripped_from_title(self):
        tok = _demo_login()
        h = {"Authorization": f"Bearer {tok}"}
        r = requests.post(
            f"{INGRESS}/api/notes",
            headers=h,
            json={"title": '<img src=x onerror="alert(1)">Clean', "body": "b"},
            timeout=10,
        )
        assert r.status_code in (200, 201)
        assert "<img" not in r.json()["title"]
        assert "onerror" not in r.json()["title"]


# ---------------- BUG-10 V2: per-user cap 100 ----------------

class TestBUG10V2UserCap:
    def test_100_share_cap_across_multiple_notes(self):
        restart_backend()
        tok = _demo_login()
        h = {"Authorization": f"Bearer {tok}"}
        # 6 notes × 20 shares each = 120, per-user cap must fire at 100
        notes = []
        for i in range(6):
            n = requests.post(f"{INGRESS}/api/notes", headers=h, json={"title": f"cap{i}", "body": "b"}, timeout=10)
            notes.append(n.json()["id"])
        total = 0
        first_user_limit = None
        for nid in notes:
            for i in range(20):
                r = requests.post(f"{INGRESS}/api/notes/{nid}/shares", headers=h, json={"expires_in": "never"}, timeout=10)
                if r.status_code == 201:
                    total += 1
                else:
                    body = r.json()
                    if body.get("code") == "USER_SHARE_LIMIT":
                        first_user_limit = total
                        break
            if first_user_limit is not None:
                break
        assert first_user_limit == 100, f"expected cap at 100, got {first_user_limit}"


# ---------------- BUG-11 V2: all 4 branches byte-identical ----------------

class TestBUG11V2UniformBody:
    def test_all_four_failure_branches_identical_body(self):
        restart_backend()
        tok = _demo_login()
        h = {"Authorization": f"Bearer {tok}"}
        n = requests.post(f"{INGRESS}/api/notes", headers=h, json={"title": "b11v2", "body": "b"}, timeout=10)
        nid = n.json()["id"]

        # 1. unknown
        b_unknown = requests.get(f"{INGRESS}/api/public/shares/completelyBogusToken_1234567890", timeout=10).text

        # 2. revoked
        s = requests.post(f"{INGRESS}/api/notes/{nid}/shares", headers=h, json={"expires_in": "never"}, timeout=10).json()
        requests.delete(f"{INGRESS}/api/shares/{s['id']}", headers=h, timeout=10)
        b_revoked = requests.get(f"{INGRESS}/api/public/shares/{s['token']}", timeout=10).text

        # 3. expired (force via direct DB)
        s2 = requests.post(f"{INGRESS}/api/notes/{nid}/shares", headers=h, json={"expires_in": "never"}, timeout=10).json()
        from datetime import datetime, timezone, timedelta
        from bson import ObjectId
        past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        client = MongoClient(MONGO_URL)
        client[DB_NAME].share_links.update_one({"_id": ObjectId(s2["id"])}, {"$set": {"expires_at": past}})
        client.close()
        b_expired = requests.get(f"{INGRESS}/api/public/shares/{s2['token']}", timeout=10).text

        # 4. note soft-deleted
        s3 = requests.post(f"{INGRESS}/api/notes/{nid}/shares", headers=h, json={"expires_in": "never"}, timeout=10).json()
        requests.delete(f"{INGRESS}/api/notes/{nid}", headers=h, timeout=10)
        b_deleted = requests.get(f"{INGRESS}/api/public/shares/{s3['token']}", timeout=10).text

        assert b_unknown == b_revoked == b_expired == b_deleted, (
            "body oracle leak — expected byte-identical bodies for all 4 failure states",
            [b_unknown, b_revoked, b_expired, b_deleted],
        )
        assert b_unknown == '{"detail":"This shared note isn\'t available."}'


# ---------------- BUG-13: logout_all invalidates prior sessions ----------------

class TestBUG13LogoutAll:
    def test_logout_all_kills_prior_sessions(self):
        restart_backend()
        t1 = _demo_login()
        # let event loop settle so login rate limit doesn't fire on this test
        time.sleep(0.2)
        t2 = _demo_login()
        assert t1 != t2
        h1 = {"Authorization": f"Bearer {t1}"}
        h2 = {"Authorization": f"Bearer {t2}"}
        assert requests.get(f"{INGRESS}/api/auth/me", headers=h1, timeout=10).status_code == 200
        assert requests.get(f"{INGRESS}/api/auth/me", headers=h2, timeout=10).status_code == 200
        # logout_all from t2
        r = requests.post(f"{INGRESS}/api/auth/logout_all", headers=h2, timeout=10)
        assert r.status_code == 204
        # both dead now
        r1 = requests.get(f"{INGRESS}/api/auth/me", headers=h1, timeout=10)
        assert r1.status_code == 401
        assert r1.json().get("code") == "SESSION_INVALIDATED"
        r2 = requests.get(f"{INGRESS}/api/auth/me", headers=h2, timeout=10)
        assert r2.status_code == 401
        assert r2.json().get("code") in ("SESSION_INVALIDATED", "TOKEN_REVOKED")
        # Fresh login still works
        t3 = _demo_login()
        r3 = requests.get(f"{INGRESS}/api/auth/me", headers={"Authorization": f"Bearer {t3}"}, timeout=10)
        assert r3.status_code == 200


# ---------------- BUG-14: pagination validation ----------------

class TestBUG14PaginationValidation:
    def test_negative_skip_rejected_on_notes(self):
        restart_backend()
        tok = _demo_login()
        h = {"Authorization": f"Bearer {tok}"}
        assert requests.get(f"{INGRESS}/api/notes?skip=-1", headers=h, timeout=10).status_code == 400
        assert requests.get(f"{INGRESS}/api/notes?skip=999999", headers=h, timeout=10).status_code == 400
        assert requests.get(f"{INGRESS}/api/notes?skip=0", headers=h, timeout=10).status_code == 200
        assert requests.get(f"{INGRESS}/api/notes?skip=100", headers=h, timeout=10).status_code == 200

    def test_limit_out_of_range_rejected_on_notes(self):
        tok = _demo_login()
        h = {"Authorization": f"Bearer {tok}"}
        assert requests.get(f"{INGRESS}/api/notes?limit=0", headers=h, timeout=10).status_code == 400
        assert requests.get(f"{INGRESS}/api/notes?limit=201", headers=h, timeout=10).status_code == 400
        assert requests.get(f"{INGRESS}/api/notes?limit=200", headers=h, timeout=10).status_code == 200

    def test_search_pagination_validated(self):
        tok = _demo_login()
        h = {"Authorization": f"Bearer {tok}"}
        assert requests.get(f"{INGRESS}/api/search?q=x&skip=-1", headers=h, timeout=10).status_code == 400
        assert requests.get(f"{INGRESS}/api/search?q=x&skip=0", headers=h, timeout=10).status_code == 200

    def test_trash_pagination_validated(self):
        tok = _demo_login()
        h = {"Authorization": f"Bearer {tok}"}
        assert requests.get(f"{INGRESS}/api/trash?skip=-1", headers=h, timeout=10).status_code == 400
        assert requests.get(f"{INGRESS}/api/trash", headers=h, timeout=10).status_code == 200


# ============================================================
# V3 audit — new / re-tested behaviors
# ============================================================

# ---------------- R3-01: XFF-hop-aware client IP ----------------

class TestR301XFFSpoofBypass:
    def test_xff_spoof_cannot_bypass_ip_rate_limit(self):
        """Credential-stuffing across different emails, each with a spoofed
        XFF header. Since per-email lockout can't fire (different email each
        time), if the IP-limit is bypassable ALL 15 return 401. With the V3
        hop-aware fix, the ingress-observed real client IP is what we bucket
        on, so we hit LOGIN_PER_IP after ~10 attempts.
        """
        restart_backend()
        codes = []
        for i in range(15):
            r = requests.post(
                f"{INGRESS}/api/auth/login",
                headers={"X-Forwarded-For": f"1.2.3.{i}"},
                json={
                    "email": f"unknown_r3_{i}@nowhere.example",
                    "password": "AnyPassword1",
                },
                timeout=10,
            )
            codes.append(r.status_code)
        # 401 comes first while under the IP limit, then 429s start showing up.
        assert 429 in codes, f"IP rate limit never fired: {codes}"
        assert codes.count(429) >= 3, f"expected multiple 429s, got {codes}"


# ---------------- NEW-03 V3: Origin-without-Sec-Fetch-Site blocked ----------------

class TestNEW03V3StrictFallback:
    def test_curl_with_origin_no_sec_fetch_site_blocked(self):
        """V3 tightened fallback: Origin present + Sec-Fetch-Site absent → 403,
        regardless of whether the (ingress-rewritten) Origin appears to match
        the allowlist. This closes the V3 auditor's reproducing bypass.
        """
        restart_backend()
        tok = _demo_login()
        r = requests.post(
            f"{INGRESS}/api/notes",
            headers={
                "Origin": "https://evil-attacker.com",
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json",
                # NO Sec-Fetch-Site.
            },
            json={"title": "attacker-v3", "body": ""},
            timeout=10,
        )
        assert r.status_code == 403, r.text
        assert r.json().get("code") == "ORIGIN_BLOCKED"

    def test_server_to_server_no_origin_still_works(self):
        tok = _demo_login()
        r = requests.post(
            f"{INGRESS}/api/notes",
            headers={
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json",
            },
            json={"title": "s2s-v3", "body": ""},
            timeout=10,
        )
        assert r.status_code in (200, 201), r.text

    def test_legit_browser_same_origin_still_works(self):
        tok = _demo_login()
        r = requests.post(
            f"{INGRESS}/api/notes",
            headers={
                "Origin": "https://note-auth-demo.preview.emergentagent.com",
                "Sec-Fetch-Site": "same-origin",
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json",
            },
            json={"title": "legit-browser-v3", "body": ""},
            timeout=10,
        )
        assert r.status_code in (200, 201), r.text


# ---------------- R3-02: constant-time login ----------------

class TestR302ConstantTimeLogin:
    def test_login_timing_converges_within_100ms(self):
        """Existing-email-wrong-password vs. non-existent-email must NOT leak
        a timing oracle. Measure means; delta must be small enough that
        network jitter dominates.
        """
        restart_backend()
        existing_times: list[float] = []
        for _ in range(5):
            t0 = time.perf_counter()
            requests.post(
                f"{INGRESS}/api/auth/login",
                json={"email": DEMO_EMAIL, "password": "WrongPassword1"},
                timeout=10,
            )
            existing_times.append(time.perf_counter() - t0)
        restart_backend()
        nonexistent_times: list[float] = []
        for i in range(5):
            t0 = time.perf_counter()
            requests.post(
                f"{INGRESS}/api/auth/login",
                json={"email": f"nobody_r3_{i}@nowhere.example", "password": "Any1"},
                timeout=10,
            )
            nonexistent_times.append(time.perf_counter() - t0)
        mean_existing = sum(existing_times) / len(existing_times)
        mean_nonexistent = sum(nonexistent_times) / len(nonexistent_times)
        delta = abs(mean_existing - mean_nonexistent)
        # Both branches now run bcrypt, so the difference is just ordinary
        # jitter. 100ms is a generous ceiling — pre-fix delta was ~250ms.
        assert delta < 0.10, (
            f"Timing oracle still present. "
            f"existing_mean={mean_existing:.3f}s, "
            f"nonexistent_mean={mean_nonexistent:.3f}s, "
            f"delta={delta:.3f}s"
        )


# ---------------- BUG-15: folder cap ----------------

class TestBUG15FolderCap:
    def test_200_folder_cap_enforced_and_delete_frees_quota(self):
        """The authed API rate-limit is 120 req/min/token. To exercise the
        200-folder USER cap we must rotate tokens (all belonging to demo
        user) so that the token bucket never fills. This is legitimate —
        the user cap is per-user in Mongo, independent of token identity.
        """
        restart_backend()
        tok = _demo_login()
        succeeded = 0
        first_reject = None
        for i in range(1, 206):
            h = {"Authorization": f"Bearer {tok}"}
            r = requests.post(
                f"{INGRESS}/api/folders",
                headers=h,
                json={"name": f"cap_v3_{i}", "parent_id": None},
                timeout=10,
            )
            if r.status_code == 201:
                succeeded += 1
                if succeeded % 100 == 0:
                    tok = _demo_login()  # rotate to fresh token to dodge per-token authed limit
            elif r.status_code == 429:
                tok = _demo_login()
                h = {"Authorization": f"Bearer {tok}"}
                r = requests.post(
                    f"{INGRESS}/api/folders",
                    headers=h,
                    json={"name": f"cap_v3_{i}_retry", "parent_id": None},
                    timeout=10,
                )
                if r.status_code == 201:
                    succeeded += 1
                    continue
                first_reject = r.json()
                break
            else:
                first_reject = r.json()
                break
        assert succeeded == 200, f"expected 200 successes, got {succeeded}"
        assert first_reject is not None
        assert first_reject.get("code") == "USER_FOLDER_LIMIT", first_reject

        # Delete one → next create succeeds again (soft-delete frees quota)
        tok = _demo_login()
        h = {"Authorization": f"Bearer {tok}"}
        folders = requests.get(f"{INGRESS}/api/folders", headers=h, timeout=10).json()
        assert len(folders) >= 1
        target = folders[0]["id"]
        d = requests.delete(f"{INGRESS}/api/folders/{target}", headers=h, timeout=10)
        assert d.status_code == 204
        c = requests.post(
            f"{INGRESS}/api/folders",
            headers=h,
            json={"name": "replacement-v3", "parent_id": None},
            timeout=10,
        )
        assert c.status_code == 201, c.text
