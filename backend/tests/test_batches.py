from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError

from app.api.app_factory import create_app
from app.db import repository
from app.db.database import create_session_factory
from app.db.models import BatchMember, IncidentRecord
from app.models.incident_state import Incident, IncidentState

URL = "/incident-batches"
ITEM = {"title": "Login", "description": "Valid login returns 500"}


def client_for(url, root):
    return TestClient(create_app(Mock(), None, root, create_session_factory(url)))


@pytest.fixture
def client(tmp_path):
    return client_for("sqlite:///:memory:", tmp_path)


def test_priority_and_legacy_reads(client):
    items = [ITEM, dict(ITEM, title="Tax", severity="critical", category=" billing "),
             dict(ITEM, title="Refund", severity="low", priority=1)]
    response = client.post(URL, json={"incidents": items})
    assert response.status_code == 201
    batch = response.json()
    members = batch["incidents"]
    assert [m["title"] for m in members] == ["Tax", "Refund", "Login"]
    assert [m["priority"] for m in members] == [1, 1, 3]
    assert members[0]["category"] == "billing"
    assert batch["status_counts"] == {"new": 3}
    assert len({m["id"] for m in members}) == 3
    assert len(client.get("/incidents").json()) == 3
    for member in members:
        state = client.get("/incidents/" + member["id"]).json()
        assert state["incident"]["title"] == member["title"]
        assert state["evidence"] == []
    client.app.state.amd_client.generate_structured.assert_not_called()


@pytest.mark.parametrize("items", [[], [ITEM] * 101, [ITEM, dict(ITEM, title="  ")],
    [dict(ITEM, priority=True)], [dict(ITEM, priority=5)], [dict(ITEM, priority=0)],
    [dict(ITEM, severity="urgent")], [dict(ITEM, status="resolved")],
    [dict(ITEM, category=" ")], [dict(ITEM, description=" ")]])
def test_invalid_batch_writes_nothing(client, items):
    assert client.post(URL, json={"incidents": items}).status_code == 422
    assert client.get(URL).json() == client.get("/incidents").json() == []


def test_restart_and_pagination(tmp_path):
    url = f"sqlite:///{tmp_path / 'history.db'}"
    client = client_for(url, tmp_path)
    client.post("/incidents", json=ITEM)
    first = client.post(URL, json={"incidents": [ITEM] * 100}).json()
    second = client.post(URL, json={"incidents": [ITEM]}).json()
    reopened = client_for(url, tmp_path)
    assert reopened.get(URL + "/" + first["batch_id"]).json() == first
    assert reopened.get(URL + "?limit=1").json()[0]["batch_id"] == second["batch_id"]
    assert reopened.get(URL + "?offset=1").json()[0]["total"] == 100
    assert reopened.get(URL + "/missing").status_code == 404
    assert reopened.get(URL + "?limit=0").status_code == 422
    assert len(reopened.get("/incidents").json()) == 102


def test_failed_membership_write_rolls_back_incidents():
    factory = create_session_factory("sqlite:///:memory:")

    @event.listens_for(factory.kw["bind"], "before_cursor_execute")
    def fail_members(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("INSERT INTO incident_batch_members"):
            raise IntegrityError(statement, parameters, Exception("injected failure"))

    with factory() as db:
        entries = [(IncidentState(incident=Incident(**ITEM)), "general", 3) for _ in range(2)]
        with pytest.raises(IntegrityError):
            repository.create_batch(db, "broken", entries)
        assert db.query(IncidentRecord).count() == db.query(BatchMember).count() == 0
