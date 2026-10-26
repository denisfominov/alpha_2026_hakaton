import pytest

from backend.company import db
from backend.company import index as index_module
from backend.company.index import load_or_build, reference, targets
from backend.company.profile import ProfileBuilder


@pytest.fixture(scope="module")
def built(data, tmp_path_factory):
    conn = db.connect(tmp_path_factory.mktemp("index") / "companies.db")
    yield load_or_build(data, ProfileBuilder(data), conn), conn
    conn.close()


def test_targets_are_active_clients(data):
    assert sorted(targets(data.companies)) == ["U_1", "U_2", "U_5"]


def test_postings_and_idf(built):
    index, _ = built
    assert index.companies == 3
    assert set(index.lookup("country:КИТАЙ")["uid"]) == {"U_1", "U_2"}
    china = index.lookup("country:КИТАЙ").set_index("uid")
    assert china.loc["U_1", "scope"] == "company" and china.loc["U_2", "scope"] == "group"
    assert index.df["labor_market"] == 1 and index.df["country:КИТАЙ"] == 2
    assert index.idf["labor_market"] > index.idf["country:КИТАЙ"]
    assert index.lookup("missing").empty


def test_stored_index_is_reused(data, built, monkeypatch):
    index, conn = built
    monkeypatch.setattr(index_module, "build_entries", lambda *a, **k: pytest.fail("index was rebuilt"))
    again = load_or_build(data, ProfileBuilder(data), conn)
    assert len(again.entries) == len(index.entries) and again.built_at == index.built_at
    assert again.idf.equals(index.idf)


@pytest.mark.parametrize("change", ["index_version", "data_version"])
def test_index_is_rebuilt_on_change(data, built, monkeypatch, change):
    _, conn = built
    if change == "index_version":
        monkeypatch.setattr(index_module, "INDEX_VERSION", index_module.INDEX_VERSION + 1)
    else:
        monkeypatch.setattr(data, "version", "db:999")
    calls = []
    original = index_module.build_entries
    monkeypatch.setattr(index_module, "build_entries", lambda *a, **k: calls.append(1) or original(*a, **k))
    load_or_build(data, ProfileBuilder(data), conn)
    assert calls == [1]


def test_reference(data):
    ref = reference(data.companies)
    assert {r["name"] for r in ref["regions"]} == {"region A", "region B"}
    assert {c["name"] for c in ref["countries"]} == {"КИТАЙ", "ТУРЦИЯ", "ИНДИЯ"}
    assert {"code": "46.51", "name": "activity 46.51", "companies": 1} in ref["okved"]
    assert any(f["factor"] == "key_rate" for f in ref["macro_factors"])
    assert any(i["industry"] == "trade" and "46" in i["okved"] for i in ref["industries"])
