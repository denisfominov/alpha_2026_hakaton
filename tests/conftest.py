import os
import tempfile
from pathlib import Path

import pandas as pd
import pytest

os.environ.setdefault("COMPANY_DB_PATH", str(Path(tempfile.mkdtemp()) / "companies.db"))
os.environ.setdefault("INDEX_WORKERS", "1")
os.environ.setdefault("AUTH_REQUIRED", "false")

from backend.company.load import load

COLUMNS = ["SYNTHETIC_U", "ORG_TYPE", "OKFS_NAME", "COMPANY_AGE_YEARS_GRADATION", "ECO_MARK_LABEL",
           "MAINOKVED_CODE", "MAINOKVED_NAME", "NEGATIVEMARK", "AMOUNT_WORKERS_FNS_GRADATION",
           "AMOUNT_WORKERS_SPARK_GRADATION", "CL_TYPE", "CL_PRODUCT_RKO_MARK", "CL_PRODUCT_GAR_MARK",
           "CL_PRODUCT_LOA_MARK", "CL_PRODUCT_LEA_MARK", "CL_PRODUCT_DEP_MARK", "CL_PRODUCT_ZPP_MARK", "FTS_FLAG",
           "FTS_COUNTRY_NAME", "FACTORING_MARK", "REVENUE_COMPANY", "GROUP_ID", "CITY", "REGION"]


def company(uid, okved, revenue, group, cl_type="CLIENT", loan="0.0", fts="0.0", countries="", staff="16-100",
            region="region A"):
    row = dict.fromkeys(COLUMNS, "")
    row.update(SYNTHETIC_U=uid, ORG_TYPE="COMM", MAINOKVED_CODE=okved, MAINOKVED_NAME=f"activity {okved}",
               NEGATIVEMARK="0.0", AMOUNT_WORKERS_FNS_GRADATION=staff, CL_TYPE=cl_type,
               CL_PRODUCT_LOA_MARK=loan, FTS_FLAG=fts, FTS_COUNTRY_NAME=countries, REVENUE_COMPANY=revenue,
               GROUP_ID=group, CITY="city", REGION=region)
    return row


@pytest.fixture(scope="module")
def case_folder(tmp_path_factory):
    folder = tmp_path_factory.mktemp("case")
    pd.DataFrame([
        company("U_1", "46.51", "20000000000.0", "G1", loan="1.0", fts="1.0", countries="КИТАЙ, ТУРЦИЯ",
                staff="Более 251"),
        company("U_2", "41.2", "5000000000.0", "G1", fts="1.0", countries="ИНДИЯ", region="region B"),
        company("U_3", "49.41", "1000000000.0", "G2", cl_type="PROSPECT"),
        company("U_4", "10.11", "1.0", "G3"),
        company("U_4", "10.11", "1.0", "G3"),
        company("U_5", "68.20", "1000.0", "G4"),
    ]).to_csv(folder / "df_Uid_data_hack.csv", sep=";", index=False)
    pd.DataFrame([
        {"BENEFICIARY": "U_1", "PAYER": "U_1", "PAY_AMT": 1000.0, "PAY_CNT": 1},
        {"BENEFICIARY": "U_2", "PAYER": "U_1", "PAY_AMT": 500.0, "PAY_CNT": 2},
        {"BENEFICIARY": "U_1", "PAYER": "U_3", "PAY_AMT": 100.0, "PAY_CNT": 3},
        {"BENEFICIARY": "U_1", "PAYER": "U_X", "PAY_AMT": 50.0, "PAY_CNT": 1},
        {"BENEFICIARY": "U_3", "PAYER": "U_1", "PAY_AMT": 30.0, "PAY_CNT": 1},
        {"BENEFICIARY": "U_2", "PAYER": "U_3", "PAY_AMT": 200.0, "PAY_CNT": 2},
    ]).to_csv(folder / "df_Uid_payment_hack.csv", sep=";", index=False)
    pd.DataFrame([
        {"SYNTHETIC_F": "F_1", "CITY_NAME": "city", "RC_NAME": "R", "SYNTHETIC_U": "U_1"},
        {"SYNTHETIC_F": "F_1", "CITY_NAME": "city", "RC_NAME": "R", "SYNTHETIC_U": "U_3"},
    ]).to_csv(folder / "df_Fid_Uid_link_hack.csv", sep=";", index=False)
    return folder


@pytest.fixture(scope="module")
def data(case_folder):
    return load(case_folder)
