from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from backend import factors as factor_names
from backend.match.tags import lemmas, tag_text, to_factors
from backend.schemas import MatchedFactor, NewsMatch, Provenance

TITLE_WEIGHT = 1.0
BODY_BASE_WEIGHT = 0.4
BODY_HIT_WEIGHT = 0.2
BODY_MAX_WEIGHT = 0.8
LONG_TEXT_CHARS = 2000
LONG_TEXT_MIN_HITS = 2
PROVENANCE_FACTOR = {Provenance.FACT.value: 1.0, Provenance.HYPOTHESIS.value: 0.6}
SCOPE_FACTOR = {"company": 1.0, "group": 0.5}
HALF_LIFE_HOURS = 48
UNKNOWN_TIME_FRESHNESS = 0.5
SOURCE_BONUS = 0.1
MAX_SOURCE_BONUS = 0.3
MIN_SCORE = 0.3
CONTEXT_PREFIXES = ("country:", "region:")
GENERIC_FACTORS = {factor_names.TAXES, factor_names.REGULATION}
MAX_CONTEXT_SHARE = 1.0
FOREIGN_FACTOR = 0.2
COUNTRY_SPECIFIC = {factor_names.KEY_RATE, factor_names.INFLATION, factor_names.TAXES, factor_names.REGULATION,
                    factor_names.LABOR, factor_names.CONSUMER, factor_names.REAL_ESTATE,
                    factor_names.PUBLIC_PROCUREMENT, factor_names.ENERGY_TARIFFS, factor_names.IT_REGULATION,
                    factor_names.HEALTHCARE, factor_names.TOURISM, factor_names.SANCTIONS}
RUSSIA_WORDS = {"россия", "российский", "рф", "рубль", "госдума", "минэкономразвития", "росстат"}
SOURCE_COUNTRIES = {"KZ": "КАЗАХСТАН", "BY": "БЕЛАРУСЬ", "UZ": "УЗБЕКИСТАН"}


@dataclass
class PreparedNews:
    item: dict
    sources: list
    factors: dict
    freshness: float
    bonus: float
    foreign: frozenset = frozenset()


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
    damping = min(1.0, LONG_TEXT_CHARS / max(len(text), 1))
    result = {}
    for factor, hits in to_factors(tag_text(text)).items():
        if factor in title:
            result[factor] = (TITLE_WEIGHT, hits)
        elif damping == 1.0 or len(hits) >= LONG_TEXT_MIN_HITS:
            body_weight = min(BODY_MAX_WEIGHT, BODY_BASE_WEIGHT + BODY_HIT_WEIGHT * (len(hits) - 1))
            result[factor] = (round(body_weight * damping, 4), hits)
    return result


def foreign_countries(item, factors):
    in_title = {factor for factor, (weight, _) in factors.items() if weight == TITLE_WEIGHT}
    if set(lemmas(item["title"])) & RUSSIA_WORDS or any(f.startswith("region:") for f in in_title):
        return frozenset()
    countries = {factor for factor in in_title if factor.startswith("country:")}
    if not countries and item.get("country") in SOURCE_COUNTRIES:
        countries = {factor_names.country(SOURCE_COUNTRIES[item["country"]])}
    return frozenset(countries)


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
                found = news_factors(main)
                self._factors[group_id] = (found, foreign_countries(main, found))
            found, foreign = self._factors[group_id]
            prepared.append(PreparedNews(item={**main, "news_id": group_id}, sources=sources, factors=found,
                                         freshness=freshness(main, now),
                                         bonus=min(MAX_SOURCE_BONUS, SOURCE_BONUS * (len(sources) - 1)),
                                         foreign=foreign))
        return prepared

    def score(self, news, uid):
        company = self.companies.get(uid, {})
        foreign = bool(news.foreign) and not any(country in company for country in news.foreign)
        matched = []
        for factor, (news_weight, hits) in news.factors.items():
            if factor not in company:
                continue
            company_weight, scope, provenance = company[factor]
            idf = self.idf.get(factor, 0.0)
            contribution = news_weight * company_weight * idf * PROVENANCE_FACTOR[provenance] * SCOPE_FACTOR[scope]
            if foreign and (factor in COUNTRY_SPECIFIC or factor.startswith("industry:")):
                contribution *= FOREIGN_FACTOR
            matched.append(MatchedFactor(factor=factor, contribution=round(contribution, 4), news_weight=news_weight,
                                         company_weight=company_weight, idf=idf, scope=scope,
                                         provenance=provenance, news_hits=hits))
        if not any(not is_context(m.factor) for m in matched):
            return None
        matched.sort(key=lambda m: -m.contribution)
        substance = sum(m.contribution for m in matched if not is_context(m.factor))
        context = sum(m.contribution for m in matched if is_context(m.factor))
        total = substance + min(context, substance * MAX_CONTEXT_SHARE)
        item = news.item
        return NewsMatch(
            news_id=item["news_id"], company_uid=uid,
            score=round(total * news.freshness * (1 + news.bonus), 4),
            title=item["title"], url=item.get("url"), source=item["source"], sources=news.sources,
            published_at=_time(item), freshness=round(news.freshness, 4), factors=matched)

    def for_company(self, uid, prepared, limit=20, min_score=MIN_SCORE):
        matches = [m for m in (self.score(news, uid) for news in prepared) if m and m.score >= min_score]
        return sorted(matches, key=lambda m: -m.score)[:limit]

    def for_news(self, news, limit=50, min_score=MIN_SCORE):
        candidates = {uid for factor in news.factors for uid in self.index.lookup(factor)["uid"]}
        matches = [m for m in (self.score(news, uid) for uid in candidates) if m and m.score >= min_score]
        return sorted(matches, key=lambda m: -m.score)[:limit]
