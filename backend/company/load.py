from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from backend.config import get_settings

REVENUE_STUB = 1000.0


PAYMENT_COLUMNS = ["PAYER", "BENEFICIARY", "PAY_AMT", "PAY_CNT", "INTRA_GROUP"]


@dataclass
class CaseData:
    companies: pd.DataFrame
    links: pd.DataFrame
    folder: Path
    payments: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=PAYMENT_COLUMNS))
    report: list = field(default_factory=list)


def data_dir():
    folder = get_settings().company_data_dir
    return folder if (folder / get_settings().companies_file).exists() else None


def _read(path):
    df = pd.read_csv(path, sep=";", dtype=str, keep_default_na=False)
    df = df.apply(lambda col: col.str.strip())
    return df.replace("", pd.NA)


def _okved(code):
    return code.where(~code.str.fullmatch(r"\d{2}\.\d", na=False), code + "0")


def _groups(companies, threshold, report):
    revenue = companies.groupby("GROUP_ID")["REVENUE_COMPANY"]
    companies["GROUP_SIZE"] = revenue.transform("size")
    companies["GROUP_REVENUE"] = revenue.transform("sum").where(revenue.transform("count") > 0)
    companies["IS_LARGE"] = companies["GROUP_REVENUE"] > threshold
    large = companies[companies["IS_LARGE"]]
    report.append(("groups in total", companies["GROUP_ID"].nunique()))
    report.append((f"large groups: group revenue > {threshold:,.0f}", large["GROUP_ID"].nunique()))
    report.append(("companies in large groups", len(large)))
    report.append(("active clients in large groups", int(large["IS_CLIENT"].sum())))
    return companies


def _payments(path, companies, report):
    if not path.exists():
        report.append(("payments file not found", 0))
        return pd.DataFrame(columns=PAYMENT_COLUMNS)
    payments = pd.read_csv(path, sep=";", dtype={"PAYER": str, "BENEFICIARY": str})
    report.append(("rows in payments file", len(payments)))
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
    report.append(("share of amount in own-account transfers, %", round(100 * payments.loc[own, "PAY_AMT"].sum() / total, 1)))
    payments = payments[~own]

    rows = len(payments)
    payments = payments.groupby(["PAYER", "BENEFICIARY"], as_index=False)[["PAY_AMT", "PAY_CNT"]].sum()
    report.append(("payment rows merged: repeated payer-beneficiary pair", rows - len(payments)))

    group = companies["GROUP_ID"]
    payer_group = payments["PAYER"].map(group)
    payments["INTRA_GROUP"] = payer_group.notna() & (payer_group == payments["BENEFICIARY"].map(group))
    report.append(("payments inside one group of companies", int(payments["INTRA_GROUP"].sum())))
    unknown = ~payments["PAYER"].isin(companies.index) | ~payments["BENEFICIARY"].isin(companies.index)
    report.append(("payments with a counterparty missing from companies file", int(unknown.sum())))
    report.append(("payments kept", len(payments)))
    return payments[PAYMENT_COLUMNS]


def load(folder=None):
    settings = get_settings()
    COMPANIES_FILE, LINKS_FILE = settings.companies_file, settings.links_file
    folder = Path(folder) if folder else data_dir()
    if folder is None:
        raise FileNotFoundError(f"{COMPANIES_FILE} not found: put it in data/ or set COMPANY_DATA_DIR")
    report = []

    companies = _read(folder / COMPANIES_FILE)
    report.append(("rows in companies file", len(companies)))

    dup = companies["SYNTHETIC_U"].duplicated(keep=False)
    companies = companies[~dup]
    report.append(("rows dropped: repeated SYNTHETIC_U", int(dup.sum())))

    empty = [c for c in companies.columns if companies[c].isna().all()]
    companies = companies.drop(columns=empty)
    report.append((f"fields dropped, empty in every row: {', '.join(empty) or 'none'}", len(empty)))

    code = companies["MAINOKVED_CODE"]
    fixed = _okved(code)
    report.append(("OKVED codes normalized to 00.00", int((fixed != code).sum())))
    companies["MAINOKVED_CODE"] = fixed

    revenue = pd.to_numeric(companies["REVENUE_COMPANY"], errors="coerce")
    stub = revenue == REVENUE_STUB
    companies["REVENUE_COMPANY"] = revenue.mask(stub)
    report.append(("revenue 1000 (placeholder) -> no data", int(stub.sum())))
    report.append(("revenue missing in total", int(companies["REVENUE_COMPANY"].isna().sum())))

    for col in [c for c in companies.columns if c.endswith("_MARK") or c in ("NEGATIVEMARK", "FTS_FLAG")]:
        companies[col] = pd.to_numeric(companies[col], errors="coerce").map({1.0: True, 0.0: False})

    companies["IS_CLIENT"] = companies["CL_TYPE"] == "CLIENT"
    report.append(("active clients among them", int(companies["IS_CLIENT"].sum())))
    companies = companies.set_index("SYNTHETIC_U", drop=False)
    companies = _groups(companies, settings.large_revenue_threshold, report)

    links = _read(folder / LINKS_FILE) if (folder / LINKS_FILE).exists() else pd.DataFrame(
        columns=["SYNTHETIC_F", "CITY_NAME", "RC_NAME", "SYNTHETIC_U"])
    report.append(("rows in links file", len(links)))
    links = links.drop_duplicates()
    unknown = ~links["SYNTHETIC_U"].isin(companies.index)
    links = links[~unknown].reset_index(drop=True)
    report.append(("links dropped: company not in companies file", int(unknown.sum())))
    report.append(("links kept", len(links)))

    payments = _payments(folder / settings.payments_file, companies, report)

    return CaseData(companies=companies, links=links, folder=folder, payments=payments, report=report)


if __name__ == "__main__":
    data = load()
    print(f"Folder: {data.folder}")
    for what, n in data.report:
        print(f"{n:>9}  {what}")
    print("\nExample company:")
    print(data.companies.iloc[0].to_string())
