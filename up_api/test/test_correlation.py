"""
Correlation id (datagems-eosc/user-profiler#11): read from x-tracking-correlation
(X-Correlation-ID as a fallback), returned in the errors, written in the logs and
sent on to the DMM, also from the keyword refresh started by the request
"""

import os, tempfile, uuid
os.environ["GRAFEO_DB_PATH"] = tempfile.mkdtemp()      # DB temporaneo, prima degli import
os.environ.pop("MOCK_DMM", None)

import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from up_api.main import app
from up_api.resources import security
from up_api.routers import keywords

UID = "22222222-2222-2222-2222-222222222222"
CLAIMS = {"sub": UID, "aud": ["user-profiler"], "realm_access": {"roles": ["dg_user", "dg_admin"]}}
NEW, OLD = "x-tracking-correlation", "X-Correlation-ID"


@pytest.fixture
def client():
    app.dependency_overrides[security.require_app_scope] = lambda: CLAIMS
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def dmm(monkeypatch):
    '''Fake DMM: records the correlation header of every call and answers "no queries" (404)'''
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get(NEW))
        return httpx.Response(404, json={"aplogs": []})

    real = httpx.AsyncClient
    monkeypatch.setattr(keywords.httpx, "AsyncClient",
                        lambda *a, **k: real(*a, transport=httpx.MockTransport(handler), **k))
    monkeypatch.setattr(keywords, "DMM_QUERY_RETRY_SECONDS", 0)
    return seen


def cid_of(r) -> str:
    '''The id of an error response: the same in the body and in both headers'''
    cid = r.json()["correlationId"]
    assert r.headers[NEW] == cid and r.headers[OLD] == cid
    return cid


def test_new_header_in_error_body_and_headers(client):
    assert cid_of(client.get("/nope", headers={NEW: "gw-123"})) == "gw-123"


def test_new_header_on_success_responses(client):
    r = client.get("/health", headers={NEW: "gw-ok"})
    assert r.status_code == 200 and r.headers[NEW] == "gw-ok"


def test_missing_or_empty_header_gets_new_id(client):
    ids = [cid_of(client.get("/nope")), cid_of(client.get("/nope", headers={NEW: "  ", OLD: ""}))]
    for cid in ids:
        uuid.UUID(cid)
    assert ids[0] != ids[1]


def test_legacy_header_is_kept(client):
    assert cid_of(client.get("/nope", headers={OLD: "legacy-1"})) == "legacy-1"


def test_new_header_wins_over_legacy(client):
    assert cid_of(client.get("/nope", headers={NEW: "gw-1", OLD: "legacy-1"})) == "gw-1"


def test_id_is_truncated(client):
    assert cid_of(client.get("/nope", headers={NEW: "x" * 100})) == "x" * 64


def test_id_in_logs_and_dmm_calls_of_the_refresh(client, dmm, caplog):
    '''POST /queries answers 202, then the refresh (run before TestClient returns) calls the DMM'''
    caplog.set_level(logging.INFO)
    r = client.post(f"/user/{UID}/queries", json={"query": "rainfall in Verona"},
                    headers={NEW: "gw-refresh", "Authorization": "Bearer x"})
    assert r.status_code == 202, r.text
    assert dmm and set(dmm) == {"gw-refresh"}            # every DMM attempt carries the id

    own = [rec for rec in caplog.records if rec.name.startswith("up_api")]
    notified = [rec for rec in own if "Query notified" in rec.getMessage()]
    outcome = [rec for rec in own if rec.getMessage().startswith(f"Refresh of {UID}: dmm=")]
    assert notified and outcome
    assert {rec.cid for rec in notified + outcome} == {"gw-refresh"}


def test_id_in_dmm_call_of_the_request(client, dmm):
    r = client.get(f"/user/{UID}/queries_test", headers={NEW: "gw-direct", "Authorization": "Bearer x"})
    assert r.status_code == 200, r.text
    assert dmm == ["gw-direct"]


def test_id_in_error_log(client, monkeypatch, caplog):
    monkeypatch.setattr(keywords, "DMM_URL", "http://127.0.0.1:9")
    r = client.get(f"/user/{UID}/queries_test", headers={NEW: "gw-502", "Authorization": "Bearer x"})
    assert r.status_code == 502 and cid_of(r) == "gw-502"
    assert any(rec.cid == "gw-502" and "DMM_UNREACHABLE" in rec.getMessage() for rec in caplog.records)


def test_id_in_unhandled_error(client, caplog):
    def boom():
        raise RuntimeError("boom")
    app.add_api_route("/boom-cid", boom)
    r = client.get("/boom-cid", headers={NEW: "gw-500"})
    assert r.status_code == 500 and cid_of(r) == "gw-500"
    assert any(rec.cid == "gw-500" and rec.levelno == logging.ERROR for rec in caplog.records)


def test_no_id_outside_a_request():
    assert logging.getLogger("up_api.test").makeRecord("x", logging.INFO, "f", 1, "m", (), None).cid == "-"
