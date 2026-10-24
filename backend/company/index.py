import json
import logging
import math
import time
from dataclasses import dataclass, field

import pandas as pd

from backend import factors
from backend.config import get_settings

INDEX_VERSION = 1
COLUMNS = ["uid", "group_id", "factor", "weight", "scope", "provenance"]

log = logging.getLogger("index")


@dataclass
class SensitivityIndex:
    entries: pd.DataFrame
    companies: int
    built_at: str = ""
    postings: dict = field(init=False)
    df: pd.Series = field(init=False)
    weight_sum: pd.Series = field(init=False)
    idf: pd.Series = field(init=False)

    def __post_init__(self):
        grouped = self.entries.groupby("factor")
        self.postings = {factor: frame.reset_index(drop=True) for factor, frame in grouped}
        self.df = grouped["uid"].nunique().sort_values(ascending=False)
        self.weight_sum = grouped["weight"].sum().reindex(self.df.index)
        self.idf = (self.companies / self.weight_sum).map(lambda ratio: round(math.log(1 + ratio), 4))

    def lookup(self, factor):
        return self.postings.get(factor, pd.DataFrame(columns=COLUMNS))

    def factor_stats(self):
        return [{"factor": factor, "companies": int(self.df[factor]),
                 "weight_sum": round(float(self.weight_sum[factor]), 2), "idf": float(idf)}
                for factor, idf in self.idf.sort_values().items()]


def targets(companies):
    return companies.index[companies["IS_LARGE"] & companies["IS_CLIENT"]]


def build_entries(builder, uids, progress_every=2000):
    rows = []
    started = time.monotonic()
    for i, uid in enumerate(uids, 1):
        profile = builder.build(uid)
        rows += [(uid, profile.group_id, s.factor, s.weight, s.scope, s.provenance.value)
                 for s in profile.sensitivities]
        if i % progress_every == 0:
            log.info("%d of %d companies in %.0fs", i, len(uids), time.monotonic() - started)
    return pd.DataFrame(rows, columns=COLUMNS)


def _fingerprint(data):
    return {"version": INDEX_VERSION, "threshold": get_settings().large_revenue_threshold, "data": data.version}


def load_or_build(data, builder, conn):
    fingerprint = _fingerprint(data)
    uids = targets(data.companies)
    row = conn.execute("SELECT value FROM meta WHERE key = 'sensitivity_index'").fetchone()
    if row:
        meta = json.loads(row[0])
        if meta.get("fingerprint") == fingerprint:
            entries = pd.read_sql_query(f"SELECT {', '.join(COLUMNS)} FROM sensitivity_index", conn)
            log.info("loaded %d entries from the database", len(entries))
            return SensitivityIndex(entries=entries, companies=len(uids), built_at=meta["built_at"])
    log.info("building for %d companies", len(uids))
    entries = build_entries(builder, uids)
    built_at = pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")
    with conn:
        conn.execute("DELETE FROM sensitivity_index")
        conn.executemany(f"INSERT INTO sensitivity_index ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
                         entries.astype(object).where(entries.notna(), None).values.tolist())
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('sensitivity_index', ?)",
                     (json.dumps({"fingerprint": fingerprint, "built_at": built_at}),))
    return SensitivityIndex(entries=entries, companies=len(uids), built_at=built_at)


def reference(companies):
    countries = companies["FTS_COUNTRY_NAME"].dropna().str.split(",").explode().str.strip() \
        if "FTS_COUNTRY_NAME" in companies else pd.Series(dtype=str)
    okved = companies.groupby(["MAINOKVED_CODE", "MAINOKVED_NAME"]).size().sort_values(ascending=False)
    return {
        "regions": [{"name": name, "companies": int(n)} for name, n in companies["REGION"].value_counts().items()],
        "countries": [{"name": name, "companies": int(n)} for name, n in countries[countries != ""].value_counts().items()],
        "okved": [{"code": code, "name": name, "companies": int(n)} for (code, name), n in okved.items()],
        "okved2_sections": factors.sections(),
        "macro_factors": [{"factor": factor, "description": text} for factor, text in factors.MACRO.items()],
    }
