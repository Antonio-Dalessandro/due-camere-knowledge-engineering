import pytest
from rdflib import Graph
from app import create_app
from pipeline.core import save_fixture
from datetime import date


@pytest.fixture
def client():
    save_fixture(date(2022, 1, 1))
    app = create_app({"TESTING": True, "KE_MODE": "fixture"})
    return app.test_client()


def test_pages_and_filters(client):
    for path in [
        "/",
        "/rappresentanza",
        "/rappresentanza?dimension=professione&ramo=camera",
        "/territorio",
        "/qualita",
        "/provvedimenti",
        "/provvedimenti/bill1",
        "/metodologia",
    ]:
        response = client.get(path)
        assert response.status_code == 200
        assert "fixture" in response.get_data(as_text=True).lower()
    r = client.get("/rappresentanza?dimension=eta&ramo=senato").get_data(as_text=True)
    assert "45–54" in r and "<td>Camera</td>" not in r
    assert client.get("/rappresentanza?dimension=bad").status_code == 400
    assert client.get("/provvedimenti/notfound").status_code == 404


def test_export_and_no_fallback(client):
    for name in ["integrated", "aggregates"]:
        r = client.get("/export/" + name)
        assert r.status_code == 200
        assert len(Graph().parse(data=r.data, format="turtle")) > 0
    assert client.get("/export/missing").status_code == 404
    c = create_app({"TESTING": True, "KE_MODE": "real-missing"}).test_client()
    assert c.get("/").status_code == 503


def test_real_cannot_export():
    c = create_app({"TESTING": True, "KE_MODE": "real"}).test_client()
    assert c.get("/export/integrated").status_code == 403


def test_app_defaults_to_real_data(monkeypatch):
    monkeypatch.delenv("KE_MODE", raising=False)
    assert create_app({"TESTING": True}).config["KE_MODE"] == "real"


def test_graphdb_rejects_older_snapshot(tmp_path, monkeypatch):
    import json
    import app.routes

    reports = tmp_path / "reports/generated"
    reports.mkdir(parents=True)
    data = tmp_path / "data/processed"
    data.mkdir(parents=True)
    (data / "real.trig").write_text("new snapshot", encoding="utf-8")
    (reports / "graphdb-load.json").write_text(json.dumps({
        "endpoint": "http://example.test/repositories/test",
        "mode": "real", "status": "ok", "snapshot": "old-hash",
    }), encoding="utf-8")
    monkeypatch.setattr(app.routes, "ROOT", tmp_path)
    client = create_app({
        "TESTING": True, "KE_MODE": "real", "KE_BACKEND": "graphdb",
        "KE_GRAPHDB_ENDPOINT": "http://example.test/repositories/test",
    }).test_client()
    response = client.get("/")
    assert response.status_code == 503
    assert "snapshot diverso" in response.get_data(as_text=True)


def test_group_filter(client):
    g = "https://example.org/due-camere/fixture/gruppoA"
    r = client.get("/rappresentanza", query_string={"dimension": "genere", "gruppo": g})
    assert r.status_code == 200
    content = r.get_data(as_text=True)
    assert "<td>Camera</td>" in content and "<td>Senato</td>" not in content
    assert client.get("/rappresentanza?gruppo=https://evil.example/").status_code == 400
