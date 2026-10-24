from backend import factors
from backend.vocabulary import SECTIONS, load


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
