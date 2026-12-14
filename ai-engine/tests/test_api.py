from fastapi.testclient import TestClient

import main

client = TestClient(main.app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["engine"] == "nextest-ai"


def test_unknown_route_is_404():
    assert client.get("/does-not-exist").status_code == 404


def test_generation_endpoints_are_registered():
    paths = {route.path for route in main.app.routes}
    for expected in ("/health", "/analyze/codebase", "/analyze/ast",
                     "/generate/scenarios", "/generate/scripts",
                     "/generate/continuation", "/heal/selectors"):
        assert expected in paths
