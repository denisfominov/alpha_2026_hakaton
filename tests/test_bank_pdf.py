from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import routes
from backend.bank.documents import load_catalog
from backend.config import get_settings


def test_bank_pdf_is_served_only_for_catalog_documents(tmp_path, monkeypatch):
    entry = load_catalog()[0]
    (tmp_path / "bank").mkdir()
    (tmp_path / "bank" / entry["file"]).write_bytes(b"%PDF-1.4 test")
    monkeypatch.setattr(get_settings(), "company_data_dir", tmp_path)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    client = TestClient(app)
    response = client.get(f"/api/bank/documents/{entry['id']}/pdf")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert response.content == b"%PDF-1.4 test"
    assert client.get("/api/bank/documents/unknown/pdf").status_code == 404
    assert client.get("/api/bank/documents/..%2F..%2Fsecret/pdf").status_code == 404
