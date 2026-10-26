from dataclasses import dataclass, field

from backend import factors as factor_names
from backend.analysis.bank import BankAnalytics

TOP_MEMBERS = 10
TOP_RELATED_NEWS = 5
MAX_PASSAGE_CHARS = 800


class ToolError(ValueError):
    pass


@dataclass
class AgentContext:
    profiles: object
    news: list
    bank: BankAnalytics
    cache: dict = field(default_factory=dict)

    def profile(self, uid):
        if uid not in self.profiles:
            raise ToolError(f"company {uid} not found")
        if uid not in self.cache:
            self.cache[uid] = self.profiles.build(uid)
        return self.cache[uid]


def _source(ref):
    return {"kind": ref.kind, "ref": ref.ref}


def company_profile(ctx, uid):
    p = ctx.profile(uid)
    return {
        "uid": p.uid, "industry": p.industry, "industry_label": p.industry_label,
        "okved": f"{p.okved_code} {p.okved_name}", "region": p.region, "revenue": p.revenue,
        "group_revenue": p.group_revenue, "group_revenue_over_15bn": p.is_large, "products": p.products,
        "trade_countries": p.trade_countries, "features": {f.name: f.value for f in p.features},
        "positions": [{"scope": x.scope, "key": x.key, "rank": x.rank, "peers": x.peers,
                       "revenue_share_in_sample": x.revenue_share_in_sample} for x in p.positions],
        "data_gaps": p.data_gaps,
        "source": {"kind": "company_field", "ref": uid},
    }


def sensitivities(ctx, uid, factors=None):
    wanted = set(factors or [])
    return [{"factor": s.factor, "weight": s.weight, "scope": s.scope, "provenance": s.provenance.value,
             "reasons": s.reasons, "sources": [_source(ref) for ref in s.sources]}
            for s in ctx.profile(uid).sensitivities if not wanted or s.factor in wanted]


def group_profile(ctx, uid):
    g = ctx.profile(uid).group
    if g is None:
        return {"group": None}
    return {
        "group_id": g.group_id, "size": g.size, "revenue": g.revenue, "clients": g.clients,
        "industries": [{"industry": i.industry, "label": i.label, "share": i.share} for i in g.industries],
        "regions": g.regions, "internal_amount": g.internal_amount,
        "members": [{"uid": m.uid, "industry": factor_names.industry_of(m.okved_code), "region": m.region,
                     "revenue_share": m.revenue_share, "role": m.role, "role_basis": m.role_basis}
                    for m in g.members[:TOP_MEMBERS]],
        "source": {"kind": "group", "ref": g.group_id},
    }


def _flow(flow, ref):
    if flow is None:
        return None
    return {"direction": flow.direction, "counterparties": flow.counterparties, "total_amount": flow.total_amount,
            "known_share": flow.known_share, "top1_share": flow.top1_share,
            "industries": [{"industry": i.industry, "label": i.label, "share": i.share} for i in flow.industries],
            "source": {"kind": "payment_graph", "ref": f"{ref}:{flow.direction}"}}


def counterparties(ctx, uid):
    p = ctx.profile(uid)
    result = {"company": [_flow(f, p.uid) for f in (p.incoming, p.outgoing) if f],
              "hypotheses": [{"text": c.text, "provenance": c.provenance.value, "confidence": c.confidence,
                              "sources": [_source(ref) for ref in c.sources]} for c in p.hypotheses]}
    if p.group and p.group.size > 1:
        result["group"] = [_flow(f, p.group.group_id) for f in (p.group.incoming, p.group.outgoing) if f]
    return result


def bank_analytics(ctx, query, factors=None):
    passages = ctx.bank.search(query, list(factors or []))
    return [{"id": x.id, "document": x.document, "title": x.title, "published_at": x.published_at,
             "text": x.text[:MAX_PASSAGE_CHARS], "source": {"kind": "alfa_analytics", "ref": x.id}} for x in passages]


def related_news(ctx, factors, exclude=None, limit=TOP_RELATED_NEWS):
    wanted = set(factors or [])
    found = []
    for news in ctx.news:
        shared = sorted(wanted & news.factors.keys())
        if shared and news.item["news_id"] != exclude:
            found.append((len(shared), news.freshness, news, shared))
    found.sort(key=lambda x: (-x[0], -x[1]))
    return [{"news_id": n.item["news_id"], "title": n.item["title"], "published_at": n.item.get("published_at"),
             "shared_factors": shared, "source": {"kind": "news", "ref": n.item["news_id"]}}
            for _, _, n, shared in found[:limit]]


TOOLS = {
    "company_profile": (company_profile, "uid", "company card: industry, OKVED, region, revenue, bank products, "
                                                "trade countries, position in the industry, data gaps"),
    "sensitivities": (sensitivities, "uid, factors (optional list)",
                      "factors the company is exposed to, with weight, scope (company or group), "
                      "provenance and reasons"),
    "group_profile": (group_profile, "uid", "group of companies: size, revenue, industries, members and their roles"),
    "counterparties": (counterparties, "uid", "payment counterparties of the company and its group: industries, "
                                              "concentration, hypotheses about suppliers and customers"),
    "bank_analytics": (bank_analytics, "query, factors (optional list)", "Alfa-Bank analytics passages on the topic"),
    "related_news": (related_news, "factors, exclude (optional news_id)", "other recent news with the same factors"),
}


def describe():
    return "\n".join(f"- {name}({args}): {text}" for name, (_, args, text) in TOOLS.items())


def call(ctx, name, args):
    if name not in TOOLS:
        raise ToolError(f"unknown tool {name}")
    try:
        return TOOLS[name][0](ctx, **args)
    except TypeError as e:
        raise ToolError(f"bad arguments for {name}: {e}") from e
