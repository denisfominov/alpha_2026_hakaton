import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from backend.company.load import (COMPANY_COLUMNS, LINK_COLUMNS, MARK_COLUMNS, RAW_PAYMENT_COLUMNS, CaseData, data_dir,
                                  derive, read_files)
from backend.config import get_settings


def _company_type(column):
    if column == "REVENUE_COMPANY":
        return "REAL"
    return "INTEGER" if column in MARK_COLUMNS else "TEXT"


SCHEMA = f"""
CREATE TABLE IF NOT EXISTS companies (
    {", ".join(f"{c} {_company_type(c)}" + (" PRIMARY KEY" if c == "SYNTHETIC_U" else "") for c in COMPANY_COLUMNS)},
    import_id INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS companies_group ON companies (GROUP_ID);
CREATE INDEX IF NOT EXISTS companies_okved ON companies (MAINOKVED_CODE);
CREATE TABLE IF NOT EXISTS person_links (
    SYNTHETIC_F TEXT NOT NULL,
    CITY_NAME TEXT,
    RC_NAME TEXT,
    SYNTHETIC_U TEXT NOT NULL,
    import_id INTEGER NOT NULL,
    PRIMARY KEY (SYNTHETIC_F, SYNTHETIC_U)
);
CREATE INDEX IF NOT EXISTS person_links_company ON person_links (SYNTHETIC_U);
CREATE TABLE IF NOT EXISTS payments (
    PAYER TEXT NOT NULL,
    BENEFICIARY TEXT NOT NULL,
    PAY_AMT REAL NOT NULL,
    PAY_CNT INTEGER,
    import_id INTEGER NOT NULL,
    PRIMARY KEY (PAYER, BENEFICIARY)
);
CREATE INDEX IF NOT EXISTS payments_beneficiary ON payments (BENEFICIARY);
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    companies INTEGER NOT NULL DEFAULT 0,
    links INTEGER NOT NULL DEFAULT 0,
    payments INTEGER NOT NULL DEFAULT 0,
    report TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS sensitivity_index (
    uid TEXT NOT NULL,
    group_id TEXT,
    factor TEXT NOT NULL,
    weight REAL NOT NULL,
    scope TEXT NOT NULL,
    provenance TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sensitivity_index_factor ON sensitivity_index (factor);
CREATE INDEX IF NOT EXISTS sensitivity_index_uid ON sensitivity_index (uid);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path=None):
    conn = sqlite3.connect(path or get_settings().company_db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def is_empty(conn):
    return conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 0


def _rows(frame, columns, import_id):
    values = frame[columns].astype(object).where(frame[columns].notna(), None).values.tolist()
    return [row + [import_id] for row in values]


def _upsert(conn, table, frame, columns, import_id):
    if frame.empty:
        return 0
    conn.executemany(
        f"INSERT OR REPLACE INTO {table} ({', '.join(columns)}, import_id) VALUES ({', '.join('?' * (len(columns) + 1))})",
        _rows(frame, columns, import_id))
    return len(frame)


def import_case(conn, folder):
    folder = Path(folder)
    started_at = _now()
    companies, links, payments, report = read_files(folder)
    companies = companies.copy()
    for column in MARK_COLUMNS:
        companies[column] = companies[column].map({True: 1, False: 0})
    with conn:
        import_id = conn.execute("INSERT INTO imports (source, started_at) VALUES (?, ?)",
                                 (str(folder), started_at)).lastrowid
        counts = {
            "companies": _upsert(conn, "companies", companies, COMPANY_COLUMNS, import_id),
            "links": _upsert(conn, "person_links", links, LINK_COLUMNS, import_id),
            "payments": _upsert(conn, "payments", payments, RAW_PAYMENT_COLUMNS, import_id),
        }
        conn.execute("UPDATE imports SET finished_at = ?, companies = ?, links = ?, payments = ?, report = ? "
                     "WHERE id = ?", (_now(), counts["companies"], counts["links"], counts["payments"],
                                      json.dumps(report, ensure_ascii=False), import_id))
    return {"import_id": import_id, **counts, "report": report}


def last_import_id(conn):
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM imports WHERE finished_at IS NOT NULL").fetchone()[0]


def _read(conn, table, columns):
    frame = pd.read_sql_query(f"SELECT {', '.join(columns)} FROM {table}", conn)
    for column in frame.columns:
        if pd.api.types.is_string_dtype(frame[column]):
            frame[column] = pd.array(frame[column].tolist(), dtype="str")
    return frame


def read_case(conn):
    companies = _read(conn, "companies", COMPANY_COLUMNS)
    for column in MARK_COLUMNS:
        companies[column] = companies[column].map({1: True, 0: False})
    companies["REVENUE_COMPANY"] = pd.to_numeric(companies["REVENUE_COMPANY"])
    companies = companies.set_index("SYNTHETIC_U", drop=False)
    links = _read(conn, "person_links", LINK_COLUMNS)
    payments = _read(conn, "payments", RAW_PAYMENT_COLUMNS)
    import_id = last_import_id(conn)
    report = [("imports into the database", import_id)]
    companies, links, payments = derive(companies, links, payments, report)
    return CaseData(companies=companies, links=links, folder=None, payments=payments, report=report,
                    version=f"db:{import_id}")


def open_case(path=None):
    conn = connect(path)
    try:
        if is_empty(conn):
            folder = data_dir()
            if folder is None:
                raise FileNotFoundError("company database is empty and no case CSV files were found in data/")
            import_case(conn, folder)
        return read_case(conn)
    finally:
        conn.close()


def imports(conn):
    rows = conn.execute("SELECT id, source, started_at, finished_at, companies, links, payments FROM imports "
                        "ORDER BY id").fetchall()
    keys = ["id", "source", "started_at", "finished_at", "companies", "links", "payments"]
    return [dict(zip(keys, row)) for row in rows]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Company database")
    commands = parser.add_subparsers(dest="command", required=True)
    load_cmd = commands.add_parser("import", help="import case CSV files, adding new and updating existing records")
    load_cmd.add_argument("folder", nargs="?", type=Path, help="folder with the case CSV files (default: data/)")
    commands.add_parser("status", help="show imports and table sizes")
    args = parser.parse_args()

    conn = connect()
    if args.command == "import":
        result = import_case(conn, args.folder or data_dir())
        print(f"import #{result['import_id']}: {result['companies']} companies, {result['links']} links, "
              f"{result['payments']} payments")
    for item in imports(conn):
        print(item)
    for table in ("companies", "person_links", "payments", "sensitivity_index"):
        print(f"{table}: {conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]}")
