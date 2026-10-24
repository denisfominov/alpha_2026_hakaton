import pandas as pd
import pytest

from backend.company import db
from backend.company.load import load
from conftest import company


@pytest.fixture
def conn(tmp_path):
    conn = db.connect(tmp_path / "companies.db")
    yield conn
    conn.close()


def values(frame, column):
    return frame[column].astype(object).where(frame[column].notna(), None).sort_index().tolist()


def test_import_and_read_match_csv_load(conn, case_folder):
    result = db.import_case(conn, case_folder)
    assert (result["companies"], result["links"], result["payments"]) == (4, 2, 5)
    stored, direct = db.read_case(conn), load(case_folder)
    assert sorted(stored.companies.index) == sorted(direct.companies.index)
    for column in ("GROUP_REVENUE", "IS_LARGE", "IS_CLIENT", "REVENUE_COMPANY", "CL_PRODUCT_LOA_MARK", "FTS_FLAG",
                   "FTS_COUNTRY_NAME", "MAINOKVED_CODE"):
        assert values(stored.companies, column) == values(direct.companies, column), column
    key = ["PAYER", "BENEFICIARY"]
    assert stored.payments.sort_values(key).values.tolist() == direct.payments.sort_values(key).values.tolist()
    assert stored.version == "db:1"


def test_second_import_adds_and_updates_companies(conn, case_folder, tmp_path):
    db.import_case(conn, case_folder)
    extra = tmp_path / "extra"
    extra.mkdir()
    pd.DataFrame([
        company("U_10", "46.90", "3000000000.0", "G1", region="region C"),
        company("U_2", "41.2", "7000000000.0", "G1"),
    ]).to_csv(extra / "df_Uid_data_hack.csv", sep=";", index=False)
    pd.DataFrame([{"BENEFICIARY": "U_10", "PAYER": "U_1", "PAY_AMT": 70.0, "PAY_CNT": 1},
                  {"BENEFICIARY": "U_1", "PAYER": "U_3", "PAY_AMT": 999.0, "PAY_CNT": 9}]) \
        .to_csv(extra / "df_Uid_payment_hack.csv", sep=";", index=False)

    result = db.import_case(conn, extra)
    assert (result["companies"], result["links"], result["payments"]) == (2, 0, 2)
    case = db.read_case(conn)
    companies, payments = case.companies, case.payments.set_index(["PAYER", "BENEFICIARY"])
    assert len(companies) == 5
    assert companies.loc["U_2", "REVENUE_COMPANY"] == 7e9
    assert companies.loc["U_1", "GROUP_REVENUE"] == 30e9 and companies.loc["U_1", "GROUP_SIZE"] == 3
    assert payments.loc[("U_1", "U_10"), "INTRA_GROUP"]
    assert payments.loc[("U_3", "U_1"), "PAY_AMT"] == 999
    assert len(case.links) == 2
    assert case.version == "db:2"
    assert [i["companies"] for i in db.imports(conn)] == [4, 2]


def test_open_case_imports_csv_into_empty_database(tmp_path, monkeypatch, case_folder):
    monkeypatch.setattr(db, "data_dir", lambda: case_folder)
    path = tmp_path / "fresh.db"
    assert len(db.open_case(path).companies) == 4
    monkeypatch.setattr(db, "data_dir", lambda: None)
    assert len(db.open_case(path).companies) == 4


def test_open_case_without_data_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "data_dir", lambda: None)
    with pytest.raises(FileNotFoundError):
        db.open_case(tmp_path / "empty.db")
