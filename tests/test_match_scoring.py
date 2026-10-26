import pandas as pd
import pytest

from backend.analysis.match import TITLE_WEIGHT, Matcher, foreign_countries, news_factors
from backend.company.index import SensitivityIndex

FILLER = " Обычный текст без отраслевых слов про погоду и выходные." * 60


def item(title, summary="", body="", country="RU"):
    return {"id": title, "title": title, "summary": summary, "body": body, "source": "source", "country": country,
            "published_at": None, "fetched_at": "2026-10-26T00:00:00+00:00"}


def test_title_factor_keeps_full_weight_in_a_long_article():
    found = news_factors(item("Застройщики снизили цены на новостройки", body=FILLER))
    assert found["industry:construction_realty"][0] == TITLE_WEIGHT


def test_single_word_in_a_long_article_is_ignored():
    found = news_factors(item("Как провести отпуск с пользой", body=FILLER + " Цены металлов."))
    assert "industry:metals_mining" not in found


def test_body_factor_weight_shrinks_with_article_length():
    short = news_factors(item("Новости дня", summary="Нефть подорожала, нефтяной рынок растёт."))
    long = news_factors(item("Новости дня", body=FILLER + " Нефть подорожала, нефтяной рынок растёт."))
    assert long["industry:oil_gas"][0] < short["industry:oil_gas"][0]


def test_foreign_news_is_marked_unless_it_mentions_russia():
    turkey = item("ЦБ Турции снизил ключевую ставку")
    assert foreign_countries(turkey, news_factors(turkey)) == {"country:ТУРЦИЯ"}
    russia = item("Россия и Турция обсудили ключевую ставку")
    assert foreign_countries(russia, news_factors(russia)) == frozenset()
    kazakh = item("Нацбанк снизил базовую ставку", country="KZ")
    assert foreign_countries(kazakh, news_factors(kazakh)) == {"country:КАЗАХСТАН"}


def index(rows):
    entries = pd.DataFrame(rows, columns=["uid", "group_id", "factor", "weight", "scope", "provenance"])
    return SensitivityIndex(entries=entries, companies=10)


def test_foreign_country_specific_news_scores_lower_without_ties():
    matcher = Matcher(index([
        ("U_1", "G1", "key_rate", 1.0, "company", "fact"),
        ("U_2", "G2", "key_rate", 1.0, "company", "fact"),
        ("U_2", "G2", "country:ТУРЦИЯ", 0.5, "company", "fact"),
    ]))
    news = matcher.prepare([item("ЦБ Турции снизил ключевую ставку", summary="Ключевая ставка снижена.")])[0]
    without_ties, with_ties = matcher.score(news, "U_1"), matcher.score(news, "U_2")
    key_rate = lambda m: next(f.contribution for f in m.factors if f.factor == "key_rate")
    assert key_rate(without_ties) < key_rate(with_ties)


def test_country_mention_cannot_outweigh_business_factors():
    matcher = Matcher(index([
        ("U_1", "G1", "country:КАЗАХСТАН", 1.0, "company", "fact"),
        ("U_1", "G1", "key_rate", 0.1, "company", "fact"),
    ]))
    news = matcher.prepare([item("Казахстан снизил ключевую ставку")])[0]
    match = matcher.score(news, "U_1")
    contribution = {f.factor: f.contribution for f in match.factors}
    assert contribution["country:КАЗАХСТАН"] > contribution["key_rate"]
    assert match.score == pytest.approx(2 * contribution["key_rate"] * news.freshness, abs=1e-3)
