"""
Testing the new error handling system (ApiError, causes, etc.)
"""

import os, tempfile
os.environ["GRAFEO_DB_PATH"] = tempfile.mkdtemp()      # DB temporaneo, prima degli import
os.environ.pop("MOCK_DMM", None)

import pytest
from fastapi.testclient import TestClient
from up_api.main import app
from up_api.resources import security
from up_api.resources.errors import causes_from
from up_api.routers import keywords

UID = "11111111-1111-1111-1111-111111111111"
CLAIMS = {"sub": UID, "aud": ["user-profiler"]}
FIELDS = {"source", "code", "visibility", "message", "correlationId", "detail"}


@pytest.fixture
def client():
    app.dependency_overrides[security.require_app_scope] = lambda: CLAIMS
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


def check(r, status, code, visibility=None):
    assert r.status_code == status, r.text
    b = r.json()
    assert FIELDS <= b.keys() and b["source"] == "user-profiler" and b["code"] == code, b
    if visibility:
        assert b["visibility"] == visibility
    assert "Traceback" not in r.text and "127.0.0.1" not in r.text
    return b


def test_user_not_found(client):
    check(client.get(f"/user/{UID}"), 404, "USER_NOT_FOUND", "user")


def test_unknown_route(client):
    check(client.get("/nope"), 404, "HTTP_404", "system")


def test_validation(client):
    b = check(client.patch("/user/me", json={"name": "x"}), 422, "VALIDATION_ERROR", "user")
    assert b["context"]["errors"] and isinstance(b["detail"], list)


def test_invalid_orcid(client):
    check(client.get("/orcid/abc/summary"), 422, "ORCID_INVALID_ID", "user")


def test_dmm_unreachable(client, monkeypatch):
    # the dev endpoints are admin-only: give the fake token an admin role
    app.dependency_overrides[security.require_app_scope] = lambda: CLAIMS | {"realm_access": {"roles": ["dg_admin"]}}
    monkeypatch.setattr(keywords, "DMM_URL", "http://127.0.0.1:9")
    check(client.get(f"/user/{UID}/queries_test", headers={"Authorization": "Bearer x"}),
          502, "DMM_UNREACHABLE", "system")


def test_unhandled_exception_is_generic(client):
    def boom():
        raise RuntimeError("secret-host.internal")
    app.add_api_route("/boom", boom)
    r = client.get("/boom")
    check(r, 500, "INTERNAL_ERROR", "system")
    assert "secret-host" not in r.text


def test_correlation_id_is_echoed(client):
    r = client.get("/nope", headers={"X-Correlation-ID": "abc123"})
    assert r.json()["correlationId"] == "abc123" and r.headers["X-Correlation-ID"] == "abc123"


def test_missing_token():
    with TestClient(app) as c:                       # senza override
        check(c.get("/users"), 401, "TOKEN_MISSING", "system")


class FakeResp:
    def __init__(self, status, body): self.status_code, self._body = status, body
    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def test_causes_chain_keeps_order_and_adds_status():
    body = {"source": "data-model-management", "code": "AP_FAILED", "visibility": "user", "message": "m",
            "causes": [{"statusCode": 404, "source": "profiler", "code": "X", "visibility": "user", "message": "n"}]}
    causes = causes_from(FakeResp(424, body), "data-model-management")
    assert [c["source"] for c in causes] == ["data-model-management", "profiler"]
    assert causes[0]["statusCode"] == 424 and "causes" not in causes[0]


def test_causes_invalid_body_is_not_copied():
    causes = causes_from(FakeResp(500, {"stack": "secret"}), "data-model-management")
    assert causes[0]["code"] == "UPSTREAM_ERROR" and "secret" not in str(causes)
    assert causes_from(FakeResp(500, ValueError()), "dmm")[0]["code"] == "UPSTREAM_ERROR"