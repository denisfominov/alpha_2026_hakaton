import pytest

from backend.company.load import data_dir, load
from backend.match.tags import tag_text, to_factors, vocabulary


def keys(tags, section):
    return set(tags[section])


def test_key_rate_and_country():
    tags = tag_text("ЦБ Турции снизил ключевую ставку до 38%")
    assert keys(tags, "topics") == {"key_rate"} and keys(tags, "countries") == {"ТУРЦИЯ"}
    assert tags["topics"]["key_rate"] == ["ключевую ставку"]


def test_word_forms_and_phrases():
    tags = tag_text("Цены на бензин на АЗС Кузбасса выросли, перевозки по железной дороге задерживаются")
    assert keys(tags, "industries") == {"oil_gas", "transport_logistics"}
    assert keys(tags, "regions") == {"Кемеровская область"}
    assert tags["industries"]["transport_logistics"] == ["перевозки", "железной дороге"]


def test_ambiguous_words_do_not_fire():
    tags = tag_text("В связи с переносом заседания Владимир Путин провёл совещание; цена составила 100 рублей")
    assert not tags["industries"] and not tags["regions"] and "fx" not in tags["topics"]


def test_vocabulary_words_are_not_empty():
    raw, index = vocabulary()
    assert all(phrase and all(phrase) for entries in index.values() for phrase, *_ in entries)
    assert len(raw["industries"]) >= 10


def test_every_case_region_is_in_vocabulary():
    if data_dir() is None:
        pytest.skip("case CSVs are not in the repo root")
    raw, _ = vocabulary()
    assert set(load().companies["REGION"].dropna()) <= set(raw["regions"])


def test_tags_use_shared_factor_names():
    factors = to_factors(tag_text("Семейная ипотека в Татарстане подорожает; рубль укрепился к юаню; пошлины Китая"))
    assert {"real_estate", "fx", "foreign_trade", "region:Республика Татарстан", "country:КИТАЙ",
            "industry:construction_realty"} <= factors.keys()
    assert factors["fx"] == ["рубль укрепился"]


@pytest.mark.parametrize("text, expected, absent", [
    ("Китай ввёл пошлины на импорт российской стали", {"commodities:metals", "industry:metals_mining"}, set()),
    ("Рубль укрепился на фоне роста цен на нефть Brent", {"fx", "commodities:oil_gas"}, {"inflation"}),
    ("Рубль подешевел на открытии торгов", {"fx"}, set()),
    ("Рост потребительских цен замедлился", {"inflation"}, set()),
    ("Катар нарастил поставки СПГ в Пакистан", {"country:КАТАР", "country:ПАКИСТАН"}, set()),
    ("Мы стали готовить отчёт; цены на газ и бутановый баллон", set(), {"commodities:metals", "country:БУТАН"}),
])
def test_vocabulary_fixes(text, expected, absent):
    factors = to_factors(tag_text(text)).keys()
    assert expected <= factors and not absent & factors


def test_every_case_country_is_in_vocabulary():
    if data_dir() is None:
        pytest.skip("case CSVs are not in data/")
    raw, _ = vocabulary()
    countries = load().companies["FTS_COUNTRY_NAME"].dropna().str.split(",").explode().str.strip()
    assert set(countries[countries != ""]) <= set(raw["countries"])
