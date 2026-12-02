"""HTTP-level smoke test with authentication and the database pool overridden."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.app import app
from src.enums import Role
from src.security import current_user
from tests.conftest import FakePool


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 48)
    monkeypatch.setenv("SEED_DEMO", "false")
    store = SimpleNamespace(
        tag_stations={}, tag_double_records=[], tag_mapping_fits=[],
        tag_garments={}, tag_requisitions={}, tag_allocations=[], audit_events=[],
    )
    from src.services import tag_stations as service
    from src.models import tag_stations as station_model, tag_ledger

    monkeypatch.setattr(service.pool, "connection", FakePool(store).connection)
    monkeypatch.setattr(station_model, "uuid4", lambda: uuid4())
    monkeypatch.setattr(tag_ledger, "uuid4", lambda: uuid4())

    # The application lifespan opens the shared pool, runs migrations and pings
    # Redis; none of that is needed for these in-memory route tests.
    from src import app as app_module
    monkeypatch.setattr(app_module.pool, "open", lambda wait=False: None)
    monkeypatch.setattr(app_module.pool, "close", lambda: None)
    monkeypatch.setattr(app_module, "migrate", lambda: None)
    monkeypatch.setattr(app_module.client, "close", lambda: None)
    monkeypatch.setattr(app_module.client, "ping", lambda: True)

    app.dependency_overrides[current_user] = lambda: {"id": uuid4(), "role": Role.ANALYST}
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_tag_station_http_flow(client):
    created = client.post("/api/tag-stations", json={
        "code": "west-sort", "name": "West point",
        "local_vocab": ["a_hood", "a_warm"], "central_vocab": ["hood", "warm"],
    })
    assert created.status_code == 201
    station_id = created.json()["id"]
    assert created.json()["fit_version"] == 0

    for ref, local, central in [
        ("d1", "a_warm", "warm"), ("d2", "a_hood", "hood"),
        ("d3", "a_warm.a_hood", "warm.hood"),
    ]:
        response = client.post(f"/api/tag-stations/{station_id}/double-records",
                               json={"garment_ref": ref, "local_tags": local, "central_tags": central})
        assert response.status_code == 201

    fit = client.post(f"/api/tag-stations/{station_id}/fit")
    assert fit.status_code == 200
    body = fit.json()
    assert body["version"] == 1 and body["matched_garments"] == 3
    assert body["mappings"] == [[["a_hood", "hood"], ["a_warm", "warm"]]]

    # Picking before stock exists gives a structured 409, not a 500.
    client.post(f"/api/tag-stations/{station_id}/requisitions", json={
        "id": "r1", "size_band": "m", "required_tags": "warm", "location": "meal_desk"})
    no_stock = client.post(f"/api/tag-stations/{station_id}/requisitions/r1/pick")
    assert no_stock.status_code == 409
    assert no_stock.json()["code"] == "no_eligible_stock"

    # Validation errors surface as 422 with project error codes.
    bad = client.post("/api/tag-stations", json={
        "code": "bad-point", "name": "Bad", "local_vocab": ["a"], "central_vocab": ["x", "y"]})
    assert bad.status_code == 422
    assert bad.json()["code"] == "invalid_vocabulary"

    # Full pick then readback over HTTP.
    assert client.post(f"/api/tag-stations/{station_id}/garments", json={
        "id": "g1", "size_band": "m", "local_tags": "a_warm.a_hood"}).status_code == 201
    pick = client.post(f"/api/tag-stations/{station_id}/requisitions/r1/pick")
    assert pick.status_code == 200
    assert pick.json()["garment_id"] == "g1"
    readback = client.get(f"/api/tag-stations/{station_id}/requisitions/r1/readback")
    assert readback.status_code == 200
    assert readback.json()["original"] == ["g1"]
    assert readback.json()["active"]["garment_id"] == "g1"
