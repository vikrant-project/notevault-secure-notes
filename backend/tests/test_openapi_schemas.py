"""Verify OpenAPI schema exposes typed request bodies (Phase 3 fix)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL")
if not BASE_URL:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip()
                break
BASE_URL = BASE_URL.rstrip("/")


@pytest.fixture(scope="module")
def openapi():
    r = requests.get(f"{BASE_URL}/api/openapi.json", timeout=15)
    assert r.status_code == 200
    return r.json()


class TestOpenAPISchemas:
    def test_note_create_schema(self, openapi):
        s = openapi["components"]["schemas"]["NoteCreate"]
        props = s["properties"]
        assert set(["folder_id", "title", "body", "tags"]).issubset(props.keys())
        # tags: array of string (via anyOf nullable is allowed)
        tags = props["tags"]
        variants = tags.get("anyOf", [tags])
        assert any(v.get("type") == "array" and v.get("items", {}).get("type") == "string" for v in variants)

    def test_note_update_schema(self, openapi):
        s = openapi["components"]["schemas"]["NoteUpdate"]
        props = s["properties"]
        assert set(["folder_id", "title", "body", "tags"]).issubset(props.keys())
        tags = props["tags"]
        variants = tags.get("anyOf", [tags])
        assert any(v.get("type") == "array" and v.get("items", {}).get("type") == "string" for v in variants)

    def test_folder_create_schema(self, openapi):
        s = openapi["components"]["schemas"]["FolderCreate"]
        assert "name" in s["properties"]
        assert "parent_id" in s["properties"]
        assert "name" in s.get("required", [])

    def test_folder_update_schema(self, openapi):
        s = openapi["components"]["schemas"]["FolderUpdate"]
        assert "name" in s["properties"]
        assert "parent_id" in s["properties"]

    def _body_ref(self, openapi, path, method):
        op = openapi["paths"][path][method]
        return op["requestBody"]["content"]["application/json"]["schema"]

    def test_post_notes_ref(self, openapi):
        sc = self._body_ref(openapi, "/api/notes", "post")
        assert sc.get("$ref", "").endswith("/NoteCreate")

    def test_patch_notes_ref(self, openapi):
        sc = self._body_ref(openapi, "/api/notes/{note_id}", "patch")
        assert sc.get("$ref", "").endswith("/NoteUpdate")

    def test_post_folders_ref(self, openapi):
        sc = self._body_ref(openapi, "/api/folders", "post")
        assert sc.get("$ref", "").endswith("/FolderCreate")

    def test_patch_folders_ref(self, openapi):
        sc = self._body_ref(openapi, "/api/folders/{folder_id}", "patch")
        assert sc.get("$ref", "").endswith("/FolderUpdate")

    def test_no_opaque_body(self, openapi):
        """No route body should be the generic {additionalProperties: true, title: 'Body'}."""
        bad = []
        for path, methods in openapi["paths"].items():
            for method, op in methods.items():
                rb = op.get("requestBody")
                if not rb:
                    continue
                sc = rb.get("content", {}).get("application/json", {}).get("schema", {})
                if sc.get("additionalProperties") is True and sc.get("title") == "Body":
                    bad.append(f"{method.upper()} {path}")
        assert not bad, f"Opaque bodies still present: {bad}"
