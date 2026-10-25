from collections import defaultdict

import numpy as np
import pandas as pd

from backend import factors
from backend.schemas import (Claim, CompanyProfile, Counterparty, CounterpartyFlow, Feature, GroupInfo, GroupMember,
                             IndustryPosition, IndustryShare, InternalFlow, Provenance, RelatedCompany, Sensitivity,
                             SourceRef)

TOP_COUNTERPARTIES = 10
TOP_INDUSTRIES = 5
INDUSTRY_HYPOTHESIS_SHARE = 0.15
GROUP_INDUSTRY_SHARE = 0.1
CONCENTRATION_SHARE = 0.3
LOW_COVERAGE_SHARE = 0.5
TOP_MEMBERS = 20
TOP_INTERNAL_FLOWS = 10
ROLE_FLOW_SHARE = 0.7
HOLDING_OKVED = ("64.2", "70.1")
GROUP_WEIGHT = 0.6
GROUP_REGION_SHARE = 0.1
GROUP_MIN_SHARE = 0.3
COMMON_WEIGHT = 0.2

PRODUCTS = {
    "CL_PRODUCT_RKO_MARK": "settlement_account",
    "CL_PRODUCT_GAR_MARK": "bank_guarantee",
    "CL_PRODUCT_LOA_MARK": "loan",
    "CL_PRODUCT_LEA_MARK": "leasing",
    "CL_PRODUCT_DEP_MARK": "deposit",
    "CL_PRODUCT_ZPP_MARK": "payroll_project",
    "FACTORING_MARK": "factoring",
}

PRODUCT_SENSITIVITIES = {
    "loan": [(factors.KEY_RATE, 0.9, "has bank loans: debt service cost follows the key rate")],
    "leasing": [(factors.KEY_RATE, 0.7, "has leasing: lease payments follow the key rate")],
    "factoring": [(factors.KEY_RATE, 0.5, "uses factoring: discount cost follows the key rate")],
    "deposit": [(factors.KEY_RATE, 0.5, "has deposits: interest income follows the key rate")],
    "bank_guarantee": [(factors.PUBLIC_PROCUREMENT, 0.6, "uses bank guarantees, typical for tenders and contracts")],
    "payroll_project": [(factors.LABOR, 0.5, "runs a payroll project with the bank")],
}

FEATURE_FIELDS = {
    "company_age_years": "COMPANY_AGE_YEARS_GRADATION",
    "business_stage": "ECO_MARK_LABEL",
    "ownership": "OKFS_NAME",
    "workers_fns": "AMOUNT_WORKERS_FNS_GRADATION",
    "workers_spark": "AMOUNT_WORKERS_SPARK_GRADATION",
    "key_owner_known": "NEGATIVEMARK",
}

LARGE_STAFF = {"101-250": 0.6, "Более 251": 0.8}


def _value(row, column):
    value = row.get(column)
    if value is None or pd.isna(value):
        return None
    return value.item() if hasattr(value, "item") else value


def _flag(row, column):
    return bool(_value(row, column))


def _field(column):
    return SourceRef(kind="company_field", ref=column)


def _split_countries(value):
    if not value:
        return []
    return [c.strip() for c in str(value).split(",") if c.strip()]


class ProfileBuilder:
    def __init__(self, data):
        companies = data.companies
        self.companies = companies
        self.okved2 = companies["MAINOKVED_CODE"].str[:2]
        self.industry = companies["MAINOKVED_CODE"].map(
            lambda code: factors.industry_of(code) if isinstance(code, str) else None)
        self.group_index = companies.groupby("GROUP_ID").indices
        self.positions = self._positions(companies)

        payments = data.payments
        self.outgoing = payments.set_index("PAYER").sort_index()
        self.incoming = payments.set_index("BENEFICIARY").sort_index()
        self.groups = {}
        self.roles = {}
        self.group_traits = {}

        self.persons_of = defaultdict(set)
        self.companies_of = defaultdict(set)
        for person, uid in zip(data.links["SYNTHETIC_F"], data.links["SYNTHETIC_U"]):
            self.persons_of[uid].add(person)
            self.companies_of[person].add(uid)

    def _positions(self, companies):
        revenue = companies["REVENUE_COMPANY"]
        result = {}
        for scope, key in (("okved", companies["MAINOKVED_CODE"]), ("okved2", self.okved2),
                           ("region", companies["REGION"])):
            grouped = revenue.groupby(key)
            result[scope] = pd.DataFrame({
                "key": key,
                "rank": grouped.rank(ascending=False, method="min"),
                "peers": grouped.transform("count"),
                "share": revenue / grouped.transform("sum"),
            })
        return result

    def __contains__(self, uid):
        return uid in self.companies.index

    def build(self, uid):
        row = self.companies.loc[uid]
        okved2 = self.okved2.loc[uid] if pd.notna(self.okved2.loc[uid]) else None
        industry = self.industry.loc[uid] if isinstance(self.industry.loc[uid], str) else None
        products = [name for column, name in PRODUCTS.items() if _flag(row, column)]
        countries = _split_countries(_value(row, "FTS_COUNTRY_NAME"))

        profile = CompanyProfile(
            uid=uid,
            group_id=_value(row, "GROUP_ID"),
            client_type=_value(row, "CL_TYPE"),
            is_client=bool(row["IS_CLIENT"]),
            okved_code=_value(row, "MAINOKVED_CODE"),
            okved_name=_value(row, "MAINOKVED_NAME"),
            okved2=okved2,
            industry=industry,
            industry_label=factors.industry_label(industry),
            region=_value(row, "REGION"),
            city=_value(row, "CITY"),
            revenue=_value(row, "REVENUE_COMPANY"),
            group_revenue=_value(row, "GROUP_REVENUE"),
            is_large=bool(row["IS_LARGE"]),
            products=products,
            trade_countries=countries,
            features=[Feature(name=name, value=_value(row, column), source=_field(column))
                      for name, column in FEATURE_FIELDS.items() if _value(row, column) is not None],
            group=self._group(row),
            positions=self._position_list(uid),
            incoming=self._flow([uid], self.incoming, "PAYER", "incoming"),
            outgoing=self._flow([uid], self.outgoing, "BENEFICIARY", "outgoing"),
            related=self._related(uid, row),
        )
        profile.hypotheses = self._hypotheses(profile)
        profile.sensitivities = self._sensitivities(profile, row)
        profile.data_gaps = self._gaps(profile, row)
        return profile

    def _group(self, row):
        group_id = _value(row, "GROUP_ID")
        if group_id is None:
            return None
        if group_id not in self.groups:
            self.groups[group_id] = self._build_group(group_id, row)
        return self.groups[group_id]

    def _build_group(self, group_id, row):
        members = self.companies.iloc[self.group_index[group_id]]
        uids = members.index.tolist()
        paying = [uid for uid in uids if uid in self.outgoing.index]
        internal = self.outgoing.loc[paying]
        internal = internal[internal["INTRA_GROUP"]]
        received = internal.groupby("BENEFICIARY")["PAY_AMT"].sum()
        paid = internal.groupby(level=0)["PAY_AMT"].sum()
        several = len(uids) > 1
        for uid, code in members["MAINOKVED_CODE"].items():
            self.roles[uid] = self._role(None if pd.isna(code) else code,
                                         float(received.get(uid, 0)), float(paid.get(uid, 0)))
        self.group_traits[group_id] = self._group_traits(members) if several else (None, None, [])
        return GroupInfo(
            group_id=group_id,
            size=len(members),
            revenue=_value(row, "GROUP_REVENUE"),
            is_large=bool(row["IS_LARGE"]),
            clients=int(members["IS_CLIENT"].sum()),
            industries=self._industry_shares(self.industry.loc[members.index], members["REVENUE_COMPANY"]),
            regions=members["REGION"].dropna().value_counts().index[:TOP_INDUSTRIES].tolist(),
            members=self._members(members, _value(row, "GROUP_REVENUE"), received, paid) if several else [],
            internal_amount=float(internal["PAY_AMT"].sum()),
            internal_flows=[InternalFlow(payer=payer, beneficiary=r["BENEFICIARY"], amount=float(r["PAY_AMT"]),
                                         count=int(r["PAY_CNT"]))
                            for payer, r in internal.nlargest(TOP_INTERNAL_FLOWS, "PAY_AMT").iterrows()],
            incoming=self._flow(uids, self.incoming, "PAYER", "incoming") if several else None,
            outgoing=self._flow(uids, self.outgoing, "BENEFICIARY", "outgoing") if several else None,
        )

    def _group_traits(self, members):
        def column(name):
            return members[name] if name in members else pd.Series(pd.NA, index=members.index, dtype=object)

        traits = []
        countries = column("FTS_COUNTRY_NAME").map(lambda v: _split_countries(None if pd.isna(v) else v))
        traders = column("FTS_FLAG").fillna(False).astype(bool) | countries.map(bool)
        traits += [(factor, weight, "are in customs (FTS) data", traders, 0)
                   for factor, weight in ((factors.FOREIGN_TRADE, 0.9), (factors.FX, 0.8), (factors.SANCTIONS, 0.4))]
        for name in sorted({c for found in countries for c in found}):
            traits.append((factors.country(name), 0.8, f"trade with {name}",
                           countries.map(lambda found: name in found), 0))
        for column_name, product in PRODUCTS.items():
            users = column(column_name).fillna(False).astype(bool)
            traits += [(factor, weight, f"use {product.replace('_', ' ')}", users, 0)
                       for factor, weight, _ in PRODUCT_SENSITIVITIES.get(product, [])]
        for region in column("REGION").dropna().unique():
            traits.append((factors.region(region), 0.5, f"are registered in {region}", column("REGION") == region,
                           GROUP_REGION_SHARE))
        revenue = members["REVENUE_COMPANY"].fillna(0).to_numpy(dtype=float)
        return members.index, revenue, [(f, w, what, mask.to_numpy(dtype=bool), share)
                                        for f, w, what, mask, share in traits if mask.any()]

    def _members(self, members, group_revenue, received, paid):
        result = []
        for uid, member in members.sort_values("REVENUE_COMPANY", ascending=False).head(TOP_MEMBERS).iterrows():
            got, gave = float(received.get(uid, 0)), float(paid.get(uid, 0))
            revenue = _value(member, "REVENUE_COMPANY")
            role, basis = self.roles[uid]
            result.append(GroupMember(
                uid=uid,
                okved_code=_value(member, "MAINOKVED_CODE"),
                okved_name=_value(member, "MAINOKVED_NAME"),
                region=_value(member, "REGION"),
                revenue=revenue,
                revenue_share=round(revenue / group_revenue, 4) if revenue and group_revenue else None,
                is_client=bool(member["IS_CLIENT"]),
                role=role,
                role_basis=basis,
                internal_received=got,
                internal_paid=gave,
            ))
        return result

    def _role(self, okved, received, paid):
        if okved and okved.startswith(HOLDING_OKVED):
            return "holding_or_head_office", f"main activity {okved} is holding or head office management"
        total = received + paid
        if total and received >= ROLE_FLOW_SHARE * total:
            return "internal_supplier", f"{received / total:.0%} of its intra-group flow is received from members"
        if total and paid >= ROLE_FLOW_SHARE * total:
            return "internal_buyer", f"{paid / total:.0%} of its intra-group flow is paid to members"
        if okved and okved.startswith("68"):
            return "real_estate_holder", f"main activity {okved} is real estate"
        if total:
            return "operating_company", "both pays and receives inside the group"
        return "operating_company", "no payments inside the group"

    def _industry_shares(self, industries, weights, total=None):
        industries = pd.Series(industries).reset_index(drop=True)
        weights = pd.Series(weights, dtype=float).reset_index(drop=True).fillna(0)
        if weights.sum() == 0:
            weights = pd.Series(1.0, index=industries.index)
        total = total or weights.sum()
        shares = weights.groupby(industries).sum().sort_values(ascending=False) / total
        return [IndustryShare(industry=key, label=factors.industry_label(key), share=round(float(share), 4))
                for key, share in shares.head(TOP_INDUSTRIES).items() if share > 0]

    def _position_list(self, uid):
        result = []
        for scope, frame in self.positions.items():
            item = frame.loc[uid]
            if pd.isna(item["key"]):
                continue
            result.append(IndustryPosition(
                scope=scope,
                key=str(item["key"]),
                rank=None if pd.isna(item["rank"]) else int(item["rank"]),
                peers=int(item["peers"]),
                revenue_share_in_sample=None if pd.isna(item["share"]) else round(float(item["share"]), 4),
            ))
        return result

    def _flow(self, uids, frame, other, direction):
        uids = [uid for uid in uids if uid in frame.index]
        if not uids:
            return None
        rows = frame.loc[uids]
        intra = float(rows.loc[rows["INTRA_GROUP"], "PAY_AMT"].sum())
        rows = rows[~rows["INTRA_GROUP"]]
        if rows.empty:
            return CounterpartyFlow(direction=direction, total_amount=0, total_count=0, counterparties=0,
                                    intra_group_amount=intra, known_share=0)
        rows = rows.groupby(other, as_index=False)[["PAY_AMT", "PAY_CNT"]].sum()
        total = float(rows["PAY_AMT"].sum())
        share = rows["PAY_AMT"] / total
        known = rows[other].isin(self.companies.index)
        top = rows.assign(share=share).nlargest(TOP_COUNTERPARTIES, "PAY_AMT")
        return CounterpartyFlow(
            direction=direction,
            total_amount=total,
            total_count=int(rows["PAY_CNT"].sum()),
            counterparties=len(rows),
            intra_group_amount=intra,
            known_share=round(float(share[known].sum()), 4),
            top1_share=round(float(share.max()), 4),
            hhi=round(float((share ** 2).sum()), 4),
            top=[self._counterparty(r[other], r) for _, r in top.iterrows()],
            industries=self._industry_shares(self.industry.reindex(rows.loc[known, other]),
                                             rows.loc[known, "PAY_AMT"], total),
        )

    def _counterparty(self, uid, r):
        known = uid in self.companies.index
        info = self.companies.loc[uid] if known else {}
        return Counterparty(uid=uid, amount=float(r["PAY_AMT"]), count=int(r["PAY_CNT"]),
                            share=round(float(r["share"]), 4), known=known,
                            okved_code=_value(info, "MAINOKVED_CODE") if known else None,
                            okved_name=_value(info, "MAINOKVED_NAME") if known else None,
                            region=_value(info, "REGION") if known else None)

    def _related(self, uid, row):
        shared = defaultdict(int)
        for person in self.persons_of.get(uid, ()):
            for other in self.companies_of[person]:
                if other != uid:
                    shared[other] += 1
        result = []
        for other, count in sorted(shared.items(), key=lambda kv: -kv[1]):
            info = self.companies.loc[other]
            result.append(RelatedCompany(uid=other, via="person", shared_persons=count,
                                         same_group=_value(info, "GROUP_ID") == _value(row, "GROUP_ID"),
                                         okved_code=_value(info, "MAINOKVED_CODE"),
                                         region=_value(info, "REGION")))
        return result

    def _flow_claims(self, flow, ref, subject):
        if flow is None or flow.total_amount == 0:
            return []
        verb, role = {"outgoing": ("go to", "likely suppliers or contractors"),
                      "incoming": ("come from", "likely customers")}[flow.direction]
        source = SourceRef(kind="payment_graph", ref=f"{ref}:{flow.direction}")
        claims = [Claim(
            text=f"{subject}: {item.share:.0%} of {flow.direction} payments outside the group {verb} companies in "
                 f"industry {item.industry}: {role}",
            provenance=Provenance.HYPOTHESIS,
            sources=[source],
            confidence=round(min(0.9, 0.3 + item.share), 2),
        ) for item in flow.industries if item.share >= INDUSTRY_HYPOTHESIS_SHARE]
        if flow.top1_share and flow.top1_share >= CONCENTRATION_SHARE:
            claims.append(Claim(
                text=f"{subject}: one counterparty accounts for {flow.top1_share:.0%} of {flow.direction} payments "
                     f"outside the group: concentration risk",
                provenance=Provenance.FACT,
                sources=[source],
            ))
        return claims

    def _hypotheses(self, profile):
        claims = []
        for flow in (profile.outgoing, profile.incoming):
            claims += self._flow_claims(flow, profile.uid, "Company")
        group = profile.group
        if group and group.size > 1:
            for flow in (group.outgoing, group.incoming):
                claims += self._flow_claims(flow, group.group_id, "Group")
            role, basis = self.roles[profile.uid]
            claims.append(Claim(
                text=f"Role inside the group: {role} ({basis})",
                provenance=Provenance.HYPOTHESIS,
                sources=[SourceRef(kind="group", ref=group.group_id),
                         SourceRef(kind="payment_graph", ref=f"{group.group_id}:internal")],
                confidence=0.5,
            ))
        for item in profile.related:
            if not item.same_group:
                claims.append(Claim(
                    text=f"Shares {item.shared_persons} related person(s) with {item.uid} outside its group: "
                         f"possible business link",
                    provenance=Provenance.HYPOTHESIS,
                    sources=[SourceRef(kind="company_field", ref="df_Fid_Uid_link_hack:SYNTHETIC_F")],
                    confidence=0.4,
                ))
        return claims

    def _sensitivities(self, profile, row):
        merged = {}

        def add(factor, weight, reason, source, provenance=Provenance.FACT, scope="company"):
            item = merged.get(factor)
            if item is None:
                item = merged[factor] = Sensitivity(factor=factor, weight=round(weight, 2), provenance=provenance,
                                                    scope=scope)
            elif weight > item.weight:
                item.weight = round(weight, 2)
            if provenance == Provenance.FACT:
                item.provenance = Provenance.FACT
            if scope == "company":
                item.scope = "company"
            if reason not in item.reasons:
                item.reasons.append(reason)
            if source not in item.sources:
                item.sources.append(source)

        if profile.industry:
            source = _field("MAINOKVED_CODE")
            add(factors.industry(profile.industry), 1.0, f"main activity: {profile.okved_code}", source)
            for factor in factors.industry_factors(profile.industry):
                add(factor, 0.6, f"typical driver for industry {profile.industry}", source)

        for factor in (factors.TAXES, factors.REGULATION):
            add(factor, COMMON_WEIGHT, "applies to every company", SourceRef(kind="rule", ref="all_companies"))

        if profile.region:
            add(factors.region(profile.region), 0.5, "registered in the region", _field("REGION"))

        for product in profile.products:
            for factor, weight, reason in PRODUCT_SENSITIVITIES.get(product, []):
                add(factor, weight, reason, _field(next(c for c, p in PRODUCTS.items() if p == product)))

        if _flag(row, "FTS_FLAG") or profile.trade_countries:
            source = _field("FTS_COUNTRY_NAME")
            add(factors.FOREIGN_TRADE, 0.9, "present in customs (FTS) data", source)
            add(factors.FX, 0.8, "foreign trade exposes it to exchange rates", source)
            add(factors.SANCTIONS, 0.4, "foreign trade can be affected by sanctions", source)
            for name in profile.trade_countries:
                add(factors.country(name), 0.8, "foreign trade partner country", source)

        staff = _value(row, "AMOUNT_WORKERS_FNS_GRADATION")
        if staff in LARGE_STAFF:
            add(factors.LABOR, LARGE_STAFF[staff], f"headcount {staff}", _field("AMOUNT_WORKERS_FNS_GRADATION"))

        if profile.group:
            source = SourceRef(kind="group", ref=profile.group.group_id)
            for item in profile.group.industries:
                if item.industry != profile.industry and item.share >= GROUP_INDUSTRY_SHARE:
                    add(factors.industry(item.industry), 0.4,
                        f"{item.share:.0%} of group revenue is in industry {item.industry}", source, scope="group")
            uids, revenue, traits = self.group_traits[profile.group.group_id]
            if traits:
                others = np.ones(len(uids), dtype=bool)
                others[uids.get_loc(profile.uid)] = False
                total = revenue[others].sum()
            for factor, weight, what, mask, min_share in traits:
                mask = mask & others
                if not mask.any():
                    continue
                share = revenue[mask].sum() / total if total else 0
                if share < min_share:
                    continue
                lead = uids[mask][revenue[mask].argmax()]
                add(factor, weight * GROUP_WEIGHT * min(1.0, GROUP_MIN_SHARE + share),
                    f"{int(mask.sum())} other group member(s) {what} ({share:.0%} of the rest of group revenue), "
                    f"largest {lead}",
                    SourceRef(kind="group_member", ref=lead), scope="group")

        flows = [(flow, profile.uid, "company", 0.2, 0.8) for flow in (profile.outgoing, profile.incoming)]
        if profile.group:
            flows += [(flow, profile.group.group_id, "group", 0.1, 0.6)
                      for flow in (profile.group.outgoing, profile.group.incoming)]
        for flow, ref, scope, base, cap in flows:
            if flow is None:
                continue
            source = SourceRef(kind="payment_graph", ref=f"{ref}:{flow.direction}")
            for item in flow.industries:
                if item.share >= INDUSTRY_HYPOTHESIS_SHARE and item.industry != profile.industry:
                    add(factors.industry(item.industry), min(cap, base + item.share),
                        f"{item.share:.0%} of {scope} {flow.direction} payments involve industry {item.industry}",
                        source, Provenance.HYPOTHESIS, scope)

        return sorted(merged.values(), key=lambda s: -s.weight)

    def _gaps(self, profile, row):
        gaps = []
        if profile.revenue is None:
            gaps.append("revenue is missing or a placeholder")
        if profile.incoming is None and profile.outgoing is None:
            gaps.append("no payments outside own accounts")
        for flow in (profile.incoming, profile.outgoing):
            if flow and flow.total_amount and flow.known_share < LOW_COVERAGE_SHARE:
                gaps.append(f"only {flow.known_share:.0%} of {flow.direction} amount has a known counterparty profile")
        if _value(row, "ECO_MARK_LABEL") is None:
            gaps.append("business stage is missing")
        if _value(row, "AMOUNT_WORKERS_FNS_GRADATION") is None:
            gaps.append("headcount is missing")
        return gaps
