import pytest

from backend.company import index as index_module
from backend.company.index import load_or_build, reference, targets
from backend.company.profile import ProfileBuilder


@pytest.fixture(scope="module")
def built(data, tmp_path_factory):
    cache = tmp_path_factory.mktemp("index") / "index.csv"
    return load_or_build(data, ProfileBuilder(data), cache), cache


def test_targets_are_large_clients(data):
    assert sorted(targets(data.companies)) == ["U_1", "U_2"]


def test_postings_and_idf(built):
    index, _ = built
    assert index.companies == 2
    assert set(index.lookup("country:КИТАЙ")["uid"]) == {"U_1", "U_2"}
    china = index.lookup("country:КИТАЙ").set_index("uid")
    assert china.loc["U_1", "scope"] == "company" and china.loc["U_2", "scope"] == "group"
    assert index.df["labor_market"] == 1 and index.df["country:КИТАЙ"] == 2
    assert index.idf["labor_market"] > index.idf["country:КИТАЙ"]
    assert index.lookup("missing").empty


def test_cache_is_reused(data, built, monkeypatch):
    index, cache = built
    monkeypatch.setattr(index_module, "build_entries", lambda *a, **k: pytest.fail("index was rebuilt"))
    again = load_or_build(data, ProfileBuilder(data), cache)
    assert len(again.entries) == len(index.entries) and again.built_at == index.built_at


def test_cache_is_rebuilt_when_version_changes(data, built, monkeypatch):
    _, cache = built
    monkeypatch.setattr(index_module, "INDEX_VERSION", index_module.INDEX_VERSION + 1)
    calls = []
    original = index_module.build_entries
    monkeypatch.setattr(index_module, "build_entries", lambda *a, **k: calls.append(1) or original(*a, **k))
    load_or_build(data, ProfileBuilder(data), cache)
    assert calls == [1]


def test_reference(data):
    ref = reference(data.companies)
    assert {r["name"] for r in ref["regions"]} == {"region A", "region B"}
    assert {c["name"] for c in ref["countries"]} == {"КИТАЙ", "ТУРЦИЯ", "ИНДИЯ"}
    assert {"code": "46.51", "name": "activity 46.51", "companies": 1} in ref["okved"]
    assert any(f["factor"] == "key_rate" for f in ref["macro_factors"])
