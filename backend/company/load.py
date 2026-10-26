import json
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from backend.config import get_settings

REVENUE_STUB = 1000.0

COMPANY_COLUMNS = ["SYNTHETIC_U", "ORG_TYPE", "OKFS_NAME", "COMPANY_AGE_YEARS_GRADATION", "ECO_MARK_LABEL",
                   "MAINOKVED_CODE", "MAINOKVED_NAME", "NEGATIVEMARK", "AMOUNT_WORKERS_FNS_GRADATION",
                   "AMOUNT_WORKERS_SPARK_GRADATION", "CL_TYPE", "CL_PRODUCT_RKO_MARK", "CL_PRODUCT_GAR_MARK",
                   "CL_PRODUCT_LOA_MARK", "CL_PRODUCT_LEA_MARK", "CL_PRODUCT_DEP_MARK", "CL_PRODUCT_ZPP_MARK",
                   "FTS_FLAG", "FTS_COUNTRY_NAME", "FACTORING_MARK", "REVENUE_COMPANY", "GROUP_ID", "CITY", "REGION"]
MARK_COLUMNS = [c for c in COMPANY_COLUMNS if c.endswith("_MARK") or c in ("NEGATIVEMARK", "FTS_FLAG")]
LINK_COLUMNS = ["SYNTHETIC_F", "CITY_NAME", "RC_NAME", "SYNTHETIC_U"]
RAW_PAYMENT_COLUMNS = ["PAYER", "BENEFICIARY", "PAY_AMT", "PAY_CNT"]
PAYMENT_COLUMNS = RAW_PAYMENT_COLUMNS + ["INTRA_GROUP"]


@dataclass
class CaseData:
    companies: pd.DataFrame
    links: pd.DataFrame
    folder: Path | None
    payments: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=PAYMENT_COLUMNS))
    report: list = field(default_factory=list)
    version: str = ""


def data_dir():
    folder = get_settings().company_data_dir
    return folder if (folder / get_settings().companies_file).exists() else None


def _read(path):
    df = pd.read_csv(path, sep=";", dtype=str, keep_default_na=False)
    df = df.apply(lambda col: col.str.strip())
    return df.replace("", pd.NA)


def _okved(code):
    return code.where(~code.str.fullmatch(r"\d{2}\.\d", na=False), code + "0")


def clean_companies(companies, report):
    report.append(("rows in companies file", len(companies)))
    companies = companies.reindex(columns=COMPANY_COLUMNS)

    dup = companies["SYNTHETIC_U"].duplicated(keep=False)
    companies = companies[~dup].copy()
    report.append(("rows dropped: repeated SYNTHETIC_U", int(dup.sum())))

    empty = [c for c in companies.columns if companies[c].isna().all()]
    report.append((f"fields empty in every row: {', '.join(empty) or 'none'}", len(empty)))

    code = companies["MAINOKVED_CODE"]
    fixed = _okved(code)
    report.append(("OKVED codes normalized to 00.00", int((fixed != code).sum())))
    companies["MAINOKVED_CODE"] = fixed

    revenue = pd.to_numeric(companies["REVENUE_COMPANY"], errors="coerce")
    stub = revenue == REVENUE_STUB
    companies["REVENUE_COMPANY"] = revenue.mask(stub)
    report.append(("revenue 1000 (placeholder) -> no data", int(stub.sum())))
    report.append(("revenue missing in total", int(companies["REVENUE_COMPANY"].isna().sum())))

    for col in MARK_COLUMNS:
        companies[col] = pd.to_numeric(companies[col], errors="coerce").map({1.0: True, 0.0: False})
    return companies.set_index("SYNTHETIC_U", drop=False)


def clean_links(links, report):
    report.append(("rows in links file", len(links)))
    links = links.reindex(columns=LINK_COLUMNS).dropna(subset=["SYNTHETIC_F", "SYNTHETIC_U"])
    rows = len(links)
    links = links.drop_duplicates(["SYNTHETIC_F", "SYNTHETIC_U"]).reset_index(drop=True)
    report.append(("links dropped: repeated person-company pair", rows - len(links)))
    return links


def clean_payments(payments, report):
    report.append(("rows in payments file", len(payments)))
    payments = payments.reindex(columns=RAW_PAYMENT_COLUMNS)
    payments["PAYER"] = payments["PAYER"].str.strip()
    payments["BENEFICIARY"] = payments["BENEFICIARY"].str.strip()
    payments["PAY_AMT"] = pd.to_numeric(payments["PAY_AMT"], errors="coerce")
    payments["PAY_CNT"] = pd.to_numeric(payments["PAY_CNT"], errors="coerce")

    broken = payments[["PAYER", "BENEFICIARY", "PAY_AMT"]].isna().any(axis=1) | (payments["PAY_AMT"] <= 0)
    payments = payments[~broken]
    report.append(("payments dropped: missing ids or non-positive amount", int(broken.sum())))

    own = payments["PAYER"] == payments["BENEFICIARY"]
    total = payments["PAY_AMT"].sum()
    report.append(("payments dropped: transfers to own accounts", int(own.sum())))
    if total:
        report.append(("share of amount in own-account transfers, %",
                       round(100 * payments.loc[own, "PAY_AMT"].sum() / total, 1)))
    payments = payments[~own]

    rows = len(payments)
    payments = payments.groupby(["PAYER", "BENEFICIARY"], as_index=False)[["PAY_AMT", "PAY_CNT"]].sum()
    report.append(("payment rows merged: repeated payer-beneficiary pair", rows - len(payments)))
    return payments


def read_files(folder):
    settings = get_settings()
    folder = Path(folder)
    report = []
    companies = clean_companies(_read(folder / settings.companies_file), report)
    links_path, payments_path = folder / settings.links_file, folder / settings.payments_file
    links = clean_links(_read(links_path), report) if links_path.exists() else pd.DataFrame(columns=LINK_COLUMNS)
    payments = clean_payments(pd.read_csv(payments_path, sep=";", dtype={"PAYER": str, "BENEFICIARY": str}), report) \
        if payments_path.exists() else pd.DataFrame(columns=RAW_PAYMENT_COLUMNS)
    return companies, links, payments, report


def derive(companies, links, payments, report, threshold=None):
    threshold = get_settings().large_revenue_threshold if threshold is None else threshold
    companies = companies.copy()
    companies["IS_CLIENT"] = companies["CL_TYPE"] == "CLIENT"
    report.append(("companies", len(companies)))
    report.append(("active clients among them", int(companies["IS_CLIENT"].sum())))

    revenue = companies.groupby("GROUP_ID")["REVENUE_COMPANY"]
    companies["GROUP_SIZE"] = revenue.transform("size")
    companies["GROUP_REVENUE"] = revenue.transform("sum").where(revenue.transform("count") > 0)
    companies["IS_LARGE"] = companies["GROUP_REVENUE"] > threshold
    large = companies[companies["IS_LARGE"]]
    report.append(("groups in total", companies["GROUP_ID"].nunique()))
    report.append((f"large groups: group revenue > {threshold:,.0f}", large["GROUP_ID"].nunique()))
    report.append(("companies in large groups", len(large)))
    report.append(("active clients in large groups", int(large["IS_CLIENT"].sum())))

    unknown = ~links["SYNTHETIC_U"].isin(companies.index)
    links = links[~unknown].reset_index(drop=True)
    report.append(("links dropped: company not in companies data", int(unknown.sum())))
    report.append(("links kept", len(links)))

    payments = payments.astype({"PAY_AMT": "float64", "PAY_CNT": "float64"})
    group = companies["GROUP_ID"]
    payer_group = payments["PAYER"].map(group)
    payments["INTRA_GROUP"] = (payer_group.notna() & (payer_group == payments["BENEFICIARY"].map(group))).astype(bool)
    report.append(("payments inside one group of companies", int(payments["INTRA_GROUP"].sum())))
    unknown = ~payments["PAYER"].isin(companies.index) | ~payments["BENEFICIARY"].isin(companies.index)
    report.append(("payments with a counterparty missing from companies data", int(unknown.sum())))
    report.append(("payments kept", len(payments)))
    return companies, links, payments[PAYMENT_COLUMNS]


def _files_version(folder):
    settings = get_settings()
    stats = {name: [(folder / name).stat().st_size, int((folder / name).stat().st_mtime)]
             for name in (settings.companies_file, settings.links_file, settings.payments_file)
             if (folder / name).exists()}
    return "files:" + json.dumps(stats, sort_keys=True)


def load(folder=None):
    folder = Path(folder) if folder else data_dir()
    if folder is None:
        raise FileNotFoundError(f"{get_settings().companies_file} not found: put it in data/ or set COMPANY_DATA_DIR")
    companies, links, payments, report = read_files(folder)
    companies, links, payments = derive(companies, links, payments, report)
    return CaseData(companies=companies, links=links, folder=folder, payments=payments, report=report,
                    version=_files_version(folder))


if __name__ == "__main__":
    data = load()
    print(f"Folder: {data.folder}")
    for what, n in data.report:
        print(f"{n:>9}  {what}")
    print("\nExample company:")
    print(data.companies.iloc[0].to_string())
