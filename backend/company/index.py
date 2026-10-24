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
            log.info("index: %d of %d companies in %.0fs", i, len(uids), time.monotonic() - started)
    return pd.DataFrame(rows, columns=COLUMNS)


def _fingerprint(data):
    settings = get_settings()
    files = [settings.companies_file, settings.links_file, settings.payments_file]
    stats = {name: [(data.folder / name).stat().st_size, int((data.folder / name).stat().st_mtime)]
             for name in files if (data.folder / name).exists()}
    return {"version": INDEX_VERSION, "threshold": settings.large_revenue_threshold, "files": stats}


def load_or_build(data, builder, cache=None):
    cache = cache or data.folder / "sensitivity_index.csv"
    meta_path = cache.with_suffix(".json")
    fingerprint = _fingerprint(data)
    uids = targets(data.companies)
    if cache.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text())
        if meta.get("fingerprint") == fingerprint:
            entries = pd.read_csv(cache, dtype={"uid": str, "group_id": str, "factor": str})
            log.info("index: loaded %d entries from %s", len(entries), cache)
            return SensitivityIndex(entries=entries, companies=len(uids), built_at=meta["built_at"])
    log.info("index: building for %d companies", len(uids))
    entries = build_entries(builder, uids)
    built_at = pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")
    try:
        entries.to_csv(cache, index=False)
        meta_path.write_text(json.dumps({"fingerprint": fingerprint, "built_at": built_at}))
    except OSError as e:
        log.warning("index: cache not saved: %s", e)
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
