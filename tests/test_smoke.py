import pytest
from fastapi.testclient import TestClient

from backend.company.load import data_dir
from backend.main import app

pytestmark = pytest.mark.skipif(data_dir() is None, reason="case CSV files not found in data/")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["companies"] > 0


def test_company(client):
    uid = client.app.state.data.companies.index[0]
    assert client.get(f"/api/companies/{uid}").json()["SYNTHETIC_U"] == uid
    assert client.get("/api/companies/U_nope").status_code == 404


def test_large_clients_and_profile(client):
    body = client.get("/api/companies", params={"large": True, "limit": 5}).json()
    assert body["total"] > 0 and all(item["IS_LARGE"] for item in body["items"])
    uid = body["items"][0]["SYNTHETIC_U"]
    profile = client.get(f"/api/companies/{uid}/profile").json()
    assert profile["uid"] == uid and profile["is_large"] and profile["sensitivities"]
    assert client.get("/api/companies/U_nope/profile").status_code == 404


def test_reference_and_index_status(client):
    ref = client.get("/api/reference").json()
    assert ref["regions"] and ref["okved"] and ref["macro_factors"]
    assert "ready" in client.get("/api/index").json()
