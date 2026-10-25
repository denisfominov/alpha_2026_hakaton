from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from backend import factors as factor_names
from backend.match.tags import tag_text, to_factors
from backend.schemas import MatchedFactor, NewsMatch, Provenance

TITLE_WEIGHT = 1.0
BODY_BASE_WEIGHT = 0.4
BODY_HIT_WEIGHT = 0.2
BODY_MAX_WEIGHT = 0.8
PROVENANCE_FACTOR = {Provenance.FACT.value: 1.0, Provenance.HYPOTHESIS.value: 0.6}
SCOPE_FACTOR = {"company": 1.0, "group": 0.5}
HALF_LIFE_HOURS = 48
UNKNOWN_TIME_FRESHNESS = 0.5
SOURCE_BONUS = 0.1
MAX_SOURCE_BONUS = 0.3
MIN_SCORE = 0.3
CONTEXT_PREFIXES = ("country:", "region:")
GENERIC_FACTORS = {factor_names.TAXES, factor_names.REGULATION}
CONTEXT_ONLY_FACTOR = 0.3


@dataclass
class PreparedNews:
    item: dict
    sources: list
    factors: dict
    freshness: float
    bonus: float


def _time(item):
    value = item.get("published_at") or item.get("fetched_at")
    if not value:
        return None
    moment = datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _main(members):
    return max(members, key=lambda i: (bool(i.get("has_text")), len(i.get("summary") or "") + len(i.get("body") or "")))


def group_news(items):
    groups = defaultdict(list)
    for item in items:
        groups[item.get("group_id") or item["id"]].append(item)
    return [(group_id, _main(members), sorted({m["source"] for m in members})) for group_id, members in groups.items()]


def news_factors(item):
    title = to_factors(tag_text(item["title"]))
    text = " ".join([item["title"], item.get("summary") or "", item.get("body") or ""])
    result = {}
    for factor, hits in to_factors(tag_text(text)).items():
        body_weight = min(BODY_MAX_WEIGHT, BODY_BASE_WEIGHT + BODY_HIT_WEIGHT * (len(hits) - 1))
        result[factor] = (TITLE_WEIGHT if factor in title else body_weight, hits)
    return result


def is_context(factor):
    return factor.startswith(CONTEXT_PREFIXES) or factor in GENERIC_FACTORS


def freshness(item, now):
    moment = _time(item)
    if moment is None:
        return UNKNOWN_TIME_FRESHNESS
    age_hours = max((now - moment).total_seconds() / 3600, 0)
    return 0.5 ** (age_hours / HALF_LIFE_HOURS)


class Matcher:
    def __init__(self, index):
        self.index = index
        self.companies = defaultdict(dict)
        for uid, factor, weight, scope, provenance in index.entries[
                ["uid", "factor", "weight", "scope", "provenance"]].itertuples(index=False):
            self.companies[uid][factor] = (float(weight), scope, provenance)
        self.idf = index.idf.to_dict()
        self._factors = {}

    def __contains__(self, uid):
        return uid in self.companies

    def prepare(self, items, now=None):
        now = now or datetime.now(timezone.utc)
        prepared = []
        for group_id, main, sources in group_news(items):
            if group_id not in self._factors:
                self._factors[group_id] = news_factors(main)
            prepared.append(PreparedNews(item={**main, "news_id": group_id}, sources=sources,
                                         factors=self._factors[group_id], freshness=freshness(main, now),
                                         bonus=min(MAX_SOURCE_BONUS, SOURCE_BONUS * (len(sources) - 1))))
        return prepared

    def score(self, news, uid):
        company = self.companies.get(uid, {})
        matched = []
        for factor, (news_weight, hits) in news.factors.items():
            if factor not in company:
                continue
            company_weight, scope, provenance = company[factor]
            idf = self.idf.get(factor, 0.0)
            contribution = news_weight * company_weight * idf * PROVENANCE_FACTOR[provenance] * SCOPE_FACTOR[scope]
            matched.append(MatchedFactor(factor=factor, contribution=round(contribution, 4), news_weight=news_weight,
                                         company_weight=company_weight, idf=idf, scope=scope,
                                         provenance=provenance, news_hits=hits))
        if not matched:
            return None
        matched.sort(key=lambda m: -m.contribution)
        relevance = 1.0 if any(not is_context(m.factor) for m in matched) else CONTEXT_ONLY_FACTOR
        item = news.item
        return NewsMatch(
            news_id=item["news_id"], company_uid=uid,
            score=round(sum(m.contribution for m in matched) * relevance * news.freshness * (1 + news.bonus), 4),
            title=item["title"], url=item.get("url"), source=item["source"], sources=news.sources,
            published_at=_time(item), freshness=round(news.freshness, 4), factors=matched)

    def for_company(self, uid, prepared, limit=20, min_score=MIN_SCORE):
        matches = [m for m in (self.score(news, uid) for news in prepared) if m and m.score >= min_score]
        return sorted(matches, key=lambda m: -m.score)[:limit]

    def for_news(self, news, limit=50, min_score=MIN_SCORE):
        candidates = {uid for factor in news.factors for uid in self.index.lookup(factor)["uid"]}
        matches = [m for m in (self.score(news, uid) for uid in candidates) if m and m.score >= min_score]
        return sorted(matches, key=lambda m: -m.score)[:limit]
