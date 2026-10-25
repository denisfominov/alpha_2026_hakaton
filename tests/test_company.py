import pandas as pd
import pytest

from backend.company.profile import ProfileBuilder
from backend.schemas import Provenance


@pytest.fixture(scope="module")
def profile(data):
    return ProfileBuilder(data).build("U_1")


def test_cleaning(data):
    companies = data.companies
    assert "U_4" not in companies.index
    assert pd.isna(companies.loc["U_5", "REVENUE_COMPANY"])
    assert companies.loc["U_2", "MAINOKVED_CODE"] == "41.20"


def test_groups(data):
    companies = data.companies
    assert companies.loc["U_1", "GROUP_REVENUE"] == 25e9
    assert companies.loc["U_1", "IS_LARGE"] and companies.loc["U_2", "IS_LARGE"]
    assert not companies.loc["U_3", "IS_LARGE"]
    assert pd.isna(companies.loc["U_5", "GROUP_REVENUE"])


def test_payments(data):
    payments = data.payments
    assert not (payments["PAYER"] == payments["BENEFICIARY"]).any()
    intra = payments.set_index(["PAYER", "BENEFICIARY"])["INTRA_GROUP"]
    assert intra[("U_1", "U_2")] and not intra[("U_3", "U_1")]


def test_profile_flows(profile):
    incoming = profile.incoming
    assert incoming.counterparties == 2
    assert incoming.known_share == pytest.approx(100 / 150, abs=1e-3)
    assert incoming.industries[0].industry == "transport_logistics"
    assert profile.outgoing.intra_group_amount == 500
    assert profile.outgoing.counterparties == 1


def test_profile_group_and_position(profile):
    assert profile.is_large and profile.group.size == 2
    assert {i.industry for i in profile.group.industries} == {"trade", "construction_realty"}
    okved = next(p for p in profile.positions if p.scope == "okved")
    assert okved.rank == 1 and okved.peers == 1


def test_profile_sensitivities(profile):
    factors = {s.factor: s for s in profile.sensitivities}
    assert factors["key_rate"].weight == 0.9
    assert {"country:КИТАЙ", "country:ТУРЦИЯ", "foreign_trade", "labor_market"} <= factors.keys()
    assert factors["industry:trade"].weight == 1.0
    assert factors["industry:transport_logistics"].provenance == Provenance.HYPOTHESIS
    assert factors["industry:construction_realty"].provenance == Provenance.FACT
    assert factors["industry:construction_realty"].scope == "group"
    assert all(s.sources for s in profile.sensitivities)


def test_profile_hypotheses_and_links(profile):
    assert any(c.provenance == Provenance.HYPOTHESIS and "industry transport_logistics" in c.text for c in profile.hypotheses)
    assert [r.uid for r in profile.related] == ["U_3"]
    assert not profile.related[0].same_group


def test_group_members_and_roles(profile):
    members = {m.uid: m for m in profile.group.members}
    assert members["U_1"].role == "internal_buyer" and members["U_1"].internal_paid == 500
    assert members["U_2"].role == "internal_supplier" and members["U_2"].internal_received == 500
    assert members["U_1"].revenue_share == 0.8
    assert profile.group.internal_amount == 500
    assert [(f.payer, f.beneficiary) for f in profile.group.internal_flows] == [("U_1", "U_2")]
    assert any(c.text.startswith("Role inside the group: internal_buyer") for c in profile.hypotheses)


def test_group_flows(profile):
    incoming = profile.group.incoming
    assert incoming.counterparties == 2
    assert incoming.top[0].uid == "U_3" and incoming.top[0].amount == 300
    assert incoming.total_amount == 350
    assert profile.group.outgoing.intra_group_amount == 500
    assert any(c.text.startswith("Group:") for c in profile.hypotheses)


def test_single_company_group_has_no_group_flows(data):
    group = ProfileBuilder(data).build("U_3").group
    assert group.size == 1 and group.incoming is None and group.members == []


def test_group_member_traits_in_sensitivities(data, profile):
    factors = {s.factor: s for s in profile.sensitivities}
    india = factors["country:ИНДИЯ"]
    assert india.scope == "group" and india.weight == 0.48
    assert [(s.kind, s.ref) for s in india.sources] == [("group_member", "U_2")]
    assert factors["country:КИТАЙ"].scope == "company" and factors["country:КИТАЙ"].weight == 0.8
    assert factors["region:region B"].scope == "group" and factors["region:region B"].weight == 0.3

    member = {s.factor: s for s in ProfileBuilder(data).build("U_2").sensitivities}
    assert member["key_rate"].scope == "company" and member["key_rate"].weight == 0.6
    assert ("group_member", "U_1") in [(s.kind, s.ref) for s in member["key_rate"].sources]
    assert member["foreign_trade"].scope == "company" and member["foreign_trade"].weight == 0.9


def test_group_traits_exclude_company_itself(profile):
    group_sources = [s.ref for item in profile.sensitivities for s in item.sources if s.kind == "group_member"]
    assert group_sources and "U_1" not in group_sources


def test_single_company_group_has_no_group_sensitivities(data):
    assert all(s.scope == "company" for s in ProfileBuilder(data).build("U_3").sensitivities)
