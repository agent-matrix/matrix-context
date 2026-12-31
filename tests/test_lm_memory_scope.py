import asyncio
import json
import os
import runpy
import sqlite3
import threading
from contextlib import closing
from dataclasses import replace
from http.client import HTTPConnection
from pathlib import Path

import pytest

from matrix_context.lifecycle.reviewed import Lessons, Member
from matrix_context.serve.rest.reviewed import create_reviewed_app, handle

A = Member("tenant", "work", "/fixture", "worker", True)
B = replace(A, tenant="other")
QUESTION = {"scope": A.scope, "query": "hello"}
PROPOSAL = {"scope": A.scope, "expert": "procedural", "content": "hello old", "source_event": "run"}
GRANT = {
    "evidence_id": "proof",
    "reviewer": "operator",
    "expires_at": 120.0,
    "content": "hello old",
}


def proof(event="run"):
    return {
        "schema_version": "2.0",
        "run_id": event,
        "status": "passed",
        "verdict": "pass",
        "independent_reviews": [{"reviewer": "isolated-stdio-oracle", "verdict": "pass"}],
        "provenance": {"tenant_id": "tenant", "workspace_id": "work"},
    }


@pytest.fixture
def setup(tmp_path):
    records = {"proof": proof()}
    clock = [100.0]
    store = Lessons(tmp_path / "events.sqlite", records.get, lambda: clock[0])
    store.procedures = True
    return store, records, clock


def recall(store, member=A):
    response = handle(store, member, "/v1/recall", QUESTION)
    assert response["items"] == response["pack"]["items"]
    return response["items"]


def test_replay_history_conflict_and_revocation(setup):
    store, records, _ = setup
    for _ in range(2):
        handle(store, A, "/v1/remember", PROPOSAL)
    assert len(store.history(A)) == 1 and not recall(store)
    with pytest.raises(ValueError):
        store.remember(A, "run", "hello changed", "procedural")
    store.grant(A, "run", **GRANT)
    store.remember(A, "second", "hello new", "procedural", "run")
    store.remember(A, "third", "hello unverified", "procedural", "run")
    assert [i["source_event"] for i in recall(store)] == ["run"]
    with pytest.raises(ValueError):
        store.grant(A, "second", **{**GRANT, "content": "hello new"})
    records["next"] = proof("second")
    store.grant(A, "second", **{**GRANT, "content": "hello new", "evidence_id": "next"})
    (item,) = recall(store)
    assert item["version"] == 2 and item["supersedes"] == "run" and item["evidence_id"] == "next"
    assert [i["id"] for i in store.history(A)] == ["run", "second", "third"]
    records["third"] = proof("third")
    with pytest.raises(ValueError):
        store.grant(A, "third", **{**GRANT, "content": "hello unverified", "evidence_id": "third"})
    store.revoke(A, "second")
    restarted = Lessons(store.path, records.get, lambda: 101.0)
    restarted.procedures = True
    assert not recall(restarted)
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT COUNT(*) FROM active").fetchone() == (0,)


@pytest.mark.parametrize(
    "change",
    [
        {"reviewer": "worker"},
        {"content": "edited"},
        {"expires_at": 100.0},
        {"expires_at": float("inf")},
        {"evidence_id": "absent"},
    ],
)
def test_bad_grant(setup, change):
    store, _, _ = setup
    handle(store, A, "/v1/remember", PROPOSAL)
    with pytest.raises(ValueError):
        store.grant(A, "run", **{**GRANT, **change})
    assert not recall(store)


@pytest.mark.parametrize(
    "change",
    [
        {"verdict": "fail"},
        {"status": "uncertain"},
        {"independent_reviews": []},
        {"provenance": {"tenant_id": "other", "workspace_id": "work"}},
    ],
)
def test_failed_or_wrong_scope_evidence(setup, change):
    store, records, _ = setup
    handle(store, A, "/v1/remember", PROPOSAL)
    records["proof"].update(change)
    with pytest.raises(ValueError):
        store.grant(A, "run", **GRANT)


def test_current_proof_expiry_and_rollback(setup):
    store, records, clock = setup
    store.remember(A, "fail", "hello failed", "episodic")
    with pytest.raises(ValueError):
        store.grant(A, "fail", **GRANT)
    handle(store, A, "/v1/remember", PROPOSAL)
    store.grant(A, "run", **GRANT)
    for member in [B, replace(A, project="other"), replace(A, scope="/fixture/other")]:
        assert not store.recall(member, "hello", experts=("procedural", "episodic"))
    assert recall(store)
    records["proof"]["modified"] = True
    assert not recall(store)
    records.clear()
    assert not recall(store)
    records["proof"] = proof()
    clock[0] = 120.0
    assert not recall(store)
    store.procedures = False
    assert store.recall(A, "hello", experts=("episodic",))[0]["content"] == "hello failed"


@pytest.fixture
def server(setup):
    store, _, _ = setup
    members = {"a": A, "b": B, "reader": replace(A, writer=False)}
    with create_reviewed_app(store, members.get) as app:
        worker = threading.Thread(target=app.serve_forever, args=(0.02,))
        worker.start()
        try:
            yield app.server_address, members
        finally:
            app.shutdown()
            worker.join(2)
            assert not worker.is_alive()


def test_http_scope_and_allowlist(server, setup):
    addr, members = server

    def post(path, body, token="a"):
        with closing(HTTPConnection(*addr, timeout=2)) as conn:
            conn.request(
                "POST", "/v1/" + path, json.dumps(body), {"Authorization": "Bearer " + token}
            )
            response = conn.getresponse()
            assert response.getheader("Cache-Control") == "no-store"
            return response.status, json.loads(response.read())

    assert post("grant", GRANT)[0] == 404
    assert post("recall", QUESTION, "absent")[0] == 403
    assert post("remember", PROPOSAL, "reader")[0] == 403
    for scope in [None, "/", "/fixture/nested"]:
        assert post("recall", dict(QUESTION, scope=scope))[0] == 403
    for extra in [
        {"tenant_id": "tenant"},
        {"project": "work"},
        {"reviewed": True},
        {"evidence": proof()},
    ]:
        assert post("remember", {**PROPOSAL, **extra})[0] == 400
    assert post("remember", PROPOSAL)[0] == 201
    assert not post("recall", QUESTION)[1]["items"]
    setup[0].grant(A, "run", **GRANT)
    assert post("recall", QUESTION)[1]["items"]
    assert not post("recall", QUESTION, "b")[1]["items"]
    del members["a"]
    assert post("recall", QUESTION)[0] == 403


@pytest.mark.skipif(
    not os.getenv("MATRIX_LAB_CHECKS"), reason="requires pinned OS, Lab and hello sources"
)
def test_independent_observation_and_os_reader(server, setup, tmp_path):
    from app.hello_oracle import HelloOracle, SessionObserver
    from matrix_os.adapters.context import MatrixContextMemory
    from matrix_os.finalize_v2 import assess

    refs = runpy.run_path(os.environ["MATRIX_LAB_CHECKS"])
    task = refs["task"]()
    options = {"clock": lambda: refs["NOW"], "stopped": lambda job: False}
    path = tmp_path / "proof.sqlite"
    observer = SessionObserver(path, Path(os.environ["MATRIX_HELLO_ROOT"]), **options)
    report = asyncio.run(observer.capture("job", task))
    (artifact,) = report["artifacts"]
    receipt = refs["receipt"](task)
    bundle = HelloOracle(path, **options).verify(task, receipt, artifact)
    assert assess(task, receipt, artifact, bundle, refs["NOW"]) == "pass"
    store, records, _ = setup
    records["proof"] = bundle
    addr, _ = server
    url = f"http://{addr[0]}:{addr[1]}"
    first, other = MatrixContextMemory(url, "a"), MatrixContextMemory(url, "b")
    for reader in (first, other):
        reader.write(type="procedural", scope=A.scope, content=GRANT["content"], source="run")
        assert not reader.retrieve("hello", scope=A.scope)
    store.grant(A, "run", **GRANT)
    with pytest.raises(ValueError):
        store.grant(B, "run", **GRANT)
    assert first.retrieve("hello", scope=A.scope)[0]["evidence_id"] == "proof"
    assert not other.retrieve("hello", scope=A.scope)
    store.revoke(A, "run")
    assert not first.retrieve("hello", scope=A.scope)
    assert report["tool_calls"] == 1
