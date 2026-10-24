import pandas as pd
import pytest

from backend.company.load import load
from backend.company.profile import ProfileBuilder
from backend.schemas import Provenance

COLUMNS = ["SYNTHETIC_U", "ORG_TYPE", "OKFS_NAME", "COMPANY_AGE_YEARS_GRADATION", "ECO_MARK_LABEL",
           "MAINOKVED_CODE", "MAINOKVED_NAME", "NEGATIVEMARK", "AMOUNT_WORKERS_FNS_GRADATION",
           "AMOUNT_WORKERS_SPARK_GRADATION", "CL_TYPE", "CL_PRODUCT_RKO_MARK", "CL_PRODUCT_GAR_MARK",
           "CL_PRODUCT_LOA_MARK", "CL_PRODUCT_LEA_MARK", "CL_PRODUCT_DEP_MARK", "CL_PRODUCT_ZPP_MARK", "FTS_FLAG",
           "FTS_COUNTRY_NAME", "FACTORING_MARK", "REVENUE_COMPANY", "GROUP_ID", "CITY", "REGION"]


def company(uid, okved, revenue, group, cl_type="CLIENT", loan="0.0", fts="0.0", countries="", staff="16-100",
            region="region A"):
    row = dict.fromkeys(COLUMNS, "")
    row.update(SYNTHETIC_U=uid, ORG_TYPE="COMM", MAINOKVED_CODE=okved, MAINOKVED_NAME=f"activity {okved}",
               NEGATIVEMARK="0.0", AMOUNT_WORKERS_FNS_GRADATION=staff, CL_TYPE=cl_type,
               CL_PRODUCT_LOA_MARK=loan, FTS_FLAG=fts, FTS_COUNTRY_NAME=countries, REVENUE_COMPANY=revenue,
               GROUP_ID=group, CITY="city", REGION=region)
    return row


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    folder = tmp_path_factory.mktemp("case")
    pd.DataFrame([
        company("U_1", "46.51", "20000000000.0", "G1", loan="1.0", fts="1.0", countries="КИТАЙ, ТУРЦИЯ",
                staff="Более 251"),
        company("U_2", "41.2", "5000000000.0", "G1", fts="1.0", countries="ИНДИЯ", region="region B"),
        company("U_3", "42.11", "1000000000.0", "G2", cl_type="PROSPECT"),
        company("U_4", "10.11", "1.0", "G3"),
        company("U_4", "10.11", "1.0", "G3"),
        company("U_5", "68.20", "1000.0", "G4"),
    ]).to_csv(folder / "df_Uid_data_hack.csv", sep=";", index=False)
    pd.DataFrame([
        {"BENEFICIARY": "U_1", "PAYER": "U_1", "PAY_AMT": 1000.0, "PAY_CNT": 1},
        {"BENEFICIARY": "U_2", "PAYER": "U_1", "PAY_AMT": 500.0, "PAY_CNT": 2},
        {"BENEFICIARY": "U_1", "PAYER": "U_3", "PAY_AMT": 100.0, "PAY_CNT": 3},
        {"BENEFICIARY": "U_1", "PAYER": "U_X", "PAY_AMT": 50.0, "PAY_CNT": 1},
        {"BENEFICIARY": "U_3", "PAYER": "U_1", "PAY_AMT": 30.0, "PAY_CNT": 1},
        {"BENEFICIARY": "U_2", "PAYER": "U_3", "PAY_AMT": 200.0, "PAY_CNT": 2},
    ]).to_csv(folder / "df_Uid_payment_hack.csv", sep=";", index=False)
    pd.DataFrame([
        {"SYNTHETIC_F": "F_1", "CITY_NAME": "city", "RC_NAME": "R", "SYNTHETIC_U": "U_1"},
        {"SYNTHETIC_F": "F_1", "CITY_NAME": "city", "RC_NAME": "R", "SYNTHETIC_U": "U_3"},
    ]).to_csv(folder / "df_Fid_Uid_link_hack.csv", sep=";", index=False)
    return load(folder)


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
    assert incoming.industries[0].okved2 == "42"
    assert profile.outgoing.intra_group_amount == 500
    assert profile.outgoing.counterparties == 1


def test_profile_group_and_position(profile):
    assert profile.is_large and profile.group.size == 2
    assert {i.okved2 for i in profile.group.industries} == {"46", "41"}
    okved = next(p for p in profile.positions if p.scope == "okved")
    assert okved.rank == 1 and okved.peers == 1


def test_profile_sensitivities(profile):
    factors = {s.factor: s for s in profile.sensitivities}
    assert factors["key_rate"].weight == 0.9
    assert {"country:КИТАЙ", "country:ТУРЦИЯ", "foreign_trade", "labor_market"} <= factors.keys()
    assert factors["industry:42"].provenance == Provenance.HYPOTHESIS
    assert factors["industry:41"].provenance == Provenance.FACT
    assert all(s.sources for s in profile.sensitivities)


def test_profile_hypotheses_and_links(profile):
    assert any(c.provenance == Provenance.HYPOTHESIS and "OKVED 42" in c.text for c in profile.hypotheses)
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
