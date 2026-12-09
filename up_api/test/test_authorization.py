"""
Testing authorization: audience, static roles (realm_access) and the owner-or-admin rules

Only the verified token is faked (require_valid_token): 
    -> the real require_app_scope, require_admin and require_self_or_admin run on top of it
"""

import os, tempfile
os.environ["GRAFEO_DB_PATH"] = tempfile.mkdtemp()      # temp DB, before the imports
os.environ.pop("MOCK_DMM", None)

import pytest
from fastapi.testclient import TestClient
from up_api.main import app
from up_api.resources import security

UID = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"
FIELDS = {"source", "code", "visibility", "message", "correlationId", "detail"}


@pytest.fixture
def login():
    """Returns (client, as_): as_(roles, ...) sets what the fake verified token contains."""
    def as_(roles, aud=("user-profiler",), sub=UID):
        claims = {"sub": sub, "aud": list(aud), "realm_access": {"roles": roles}}
        app.dependency_overrides[security.require_valid_token] = lambda: claims

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c, as_
    app.dependency_overrides.clear()


def check(r, status, code, visibility=None):
    assert r.status_code == status, r.text
    b = r.json()
    assert FIELDS <= b.keys() and b["code"] == code, b
    if visibility:
        assert b["visibility"] == visibility


def call(c, method, path):
    # a body for POST/PATCH: authorization is evaluated before body validation anyway
    return getattr(c, method)(path, **({"json": {}} if method in ("post", "patch") else {}))


# ---------------------------------------------------------------------------
# Token: audience and static roles
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("roles", [[], ["offline_access", "default-roles-dev"]])
def test_token_without_datagems_role(login, roles):
    c, as_ = login
    as_(roles)
    check(call(c, "get", "/user/me"), 403, "ROLE_MISSING")


def test_missing_realm_access_claim(login):
    c, _ = login
    app.dependency_overrides[security.require_valid_token] = lambda: {"sub": UID, "aud": ["user-profiler"]}
    check(call(c, "get", "/user/me"), 403, "ROLE_MISSING")


def test_wrong_audience(login):
    c, as_ = login
    as_(["dg_user"], aud=["dg-app-api"])
    check(call(c, "get", "/user/me"), 403, "TOKEN_AUDIENCE")


# ---------------------------------------------------------------------------
# dg_user: own data only
# ---------------------------------------------------------------------------

def test_user_passes_on_own_endpoints(login):
    c, as_ = login
    as_(["dg_user"])
    # 404 = authorization passed, the profile just doesn't exist in the temp DB
    for path in ("/user/me", f"/user/{UID}", f"/user/{UID}/profile", f"/user/{UID}/keywords"):
        check(call(c, "get", path), 404, "USER_NOT_FOUND")


@pytest.mark.parametrize("method,path", [
    ("get", f"/user/{OTHER}"),
    ("get", f"/user/{OTHER}/profile"),
    ("get", f"/user/{OTHER}/keywords"),
    ("post", f"/user/{OTHER}/keywords"),
    ("patch", f"/user/{OTHER}"),
    ("delete", f"/user/{OTHER}"),
    ("post", f"/user/{OTHER}/queries"),
    ("get", f"/user/{OTHER}/generate-keywords"),
])
def test_user_cannot_touch_other_users(login, method, path):
    c, as_ = login
    as_(["dg_user"])
    check(call(c, method, path), 403, "FORBIDDEN", "user")


@pytest.mark.parametrize("method,path", [
    ("get", "/users"),
    ("post", "/user"),
    ("post", f"/user/{OTHER}"),
    ("get", f"/user/{UID}/queries_test"),
    ("post", f"/user/{UID}/refresh-keyword_test"),
])
def test_user_cannot_use_admin_endpoints(login, method, path):
    c, as_ = login
    as_(["dg_user"])
    check(call(c, method, path), 403, "FORBIDDEN")


# ---------------------------------------------------------------------------
# dg_admin / dg_system: allowed on other users and on admin-only endpoints
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("role", ["dg_admin", "dg_system"])
def test_privileged_roles(login, role):
    c, as_ = login
    as_([role])
    assert call(c, "get", "/users").status_code == 200
    # authorization passed: only the missing profile stops the request
    check(call(c, "get", f"/user/{OTHER}"), 404, "USER_NOT_FOUND")


# ---------------------------------------------------------------------------
# Public routes stay open
# ---------------------------------------------------------------------------

def test_public_routes_need_no_token(login):
    c, _ = login
    assert c.get("/api/v1").status_code == 200