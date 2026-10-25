import pytest

from backend import factors
from backend.company.index import targets
from backend.company.load import data_dir
from backend.company.load import load as load_case
from backend.company.profile import ProfileBuilder
from backend.vocabulary import SECTIONS, load

PROFILE_SAMPLE = 300


def test_sections_present():
    assert set(SECTIONS) <= load().keys()


def test_every_topic_has_name_description_and_words():
    for key, entry in load()["topics"].items():
        assert entry["name"] and entry["description"] and entry["words"], key


def test_company_macro_factors_are_vocabulary_topics():
    constants = {value for name, value in vars(factors).items() if name.isupper() and isinstance(value, str)}
    assert constants <= load()["topics"].keys()


def test_factor_descriptions_come_from_vocabulary():
    assert factors.MACRO == {key: entry["description"] for key, entry in load()["topics"].items()}


@pytest.mark.parametrize("code, industry", [
    ("46.71", "oil_gas"), ("46.51", "trade"), ("71.12", "construction_realty"), ("71.20", "business_services"),
    ("14.12", "light_industry"), ("06.10", "oil_gas"), (None, None), ("99.00", None),
])
def test_industry_by_longest_okved_prefix(code, industry):
    assert factors.industry_of(code) == industry


def test_industry_factors_are_topics():
    topics = load()["topics"]
    for key, entry in load()["industries"].items():
        assert entry["factors"] and set(entry["factors"]) <= topics.keys(), key


def test_common_factors_apply_to_every_company(profile_of_any):
    names = {s.factor for s in profile_of_any.sensitivities}
    assert {"taxes", "regulation"} <= names


@pytest.fixture
def profile_of_any(data):
    return ProfileBuilder(data).build("U_3")


def news_factor_names():
    raw = load()
    return ({key for key, entry in raw["topics"].items() if entry["words"]}
            | {factors.industry(key) for key, entry in raw["industries"].items() if entry["words"]}
            | {factors.country(key) for key, words in raw["countries"].items() if words}
            | {factors.region(key) for key, words in raw["regions"].items() if words})


def company_factor_names(companies):
    countries = companies["FTS_COUNTRY_NAME"].dropna().str.split(",").explode().str.strip()
    industries = {factors.industry_of(code) for code in companies["MAINOKVED_CODE"].dropna().unique()} - {None}
    constants = {value for name, value in vars(factors).items() if name.isupper() and isinstance(value, str)}
    return (constants
            | {factor for key in industries for factor in factors.industry_factors(key)}
            | {factors.industry(key) for key in industries}
            | {factors.country(name) for name in countries[countries != ""]}
            | {factors.region(name) for name in companies["REGION"].dropna()})


@pytest.fixture(scope="module")
def case():
    if data_dir() is None:
        pytest.skip("case CSVs are not in data/")
    return load_case()


def test_every_possible_company_factor_can_come_from_news(case):
    assert company_factor_names(case.companies) - news_factor_names() == set()


def test_real_profiles_use_only_news_factor_names(case):
    builder = ProfileBuilder(case)
    names = {s.factor for uid in targets(case.companies)[:PROFILE_SAMPLE] for s in builder.build(uid).sensitivities}
    assert names - news_factor_names() == set()
