from collections import Counter, defaultdict

from backend.analysis import storage
from backend.analysis.check import SECTIONS
from backend.interpret.roles import apply_role, rank
from backend.schemas import ClaimView, InsightCard, NewsLink, SourceView

FEED_WINDOW = 200
NEXT_ACTION_BY_IMPACT = {"high": "callback", "medium": "contact_manager", "low": "leave_request"}


def news_links(news_conn, news_ids):
    if not news_ids:
        return {}
    marks = ", ".join("?" * len(news_ids))
    rows = news_conn.execute(
        f"SELECT id, group_id, source, title, url, published_at FROM news_items "
        f"WHERE group_id IN ({marks}) OR id IN ({marks}) ORDER BY COALESCE(published_at, fetched_at)",
        [*news_ids, *news_ids]).fetchall()
    links = defaultdict(list)
    for row in rows:
        news_id = row["group_id"] if row["group_id"] in news_ids else row["id"]
        links[news_id].append(NewsLink(source=row["source"], title=row["title"], url=row["url"],
                                       published_at=row["published_at"]))
    return links


def source_view(ref, links, news_id):
    title, url = None, ref.get("url")
    if ref["kind"] == "news" and links.get(ref["ref"]):
        first = links[ref["ref"]][0]
        title, url = first.title, url or first.url
    elif ref["kind"] == "event_analysis" and ref["ref"] == news_id and links.get(news_id):
        title = links[news_id][0].title
    return SourceView(kind=ref["kind"], ref=ref["ref"], title=title, url=url, quote=ref.get("quote"))


def _matched_factors(conn, trace_id):
    match = storage.trace_output(conn, trace_id, "match") if trace_id else None
    return [f["factor"] for f in (match or {}).get("factors", [])]


def build_card(row, links, analysis=None, matched_factors=()):
    insight = row["insight"]
    news_id = row["news_id"]
    news = links.get(news_id, [])
    sections = {section: [ClaimView(text=c["text"], provenance=c["provenance"], confidence=c.get("confidence"),
                                    sources=[source_view(s, links, news_id) for s in c.get("sources", [])])
                          for c in insight.get(section, [])]
                for section in SECTIONS}
    counts = Counter(claim.provenance.value for claims in sections.values() for claim in claims)
    headline = sections["why_it_matters"][0].text if sections["why_it_matters"] else None
    return InsightCard(
        id=row["id"], company_uid=row["company_uid"], news_id=news_id, status=row["status"],
        created_at=row["created_at"], score=row["score"], relevance=insight["relevance"], impact=insight["impact"],
        impact_reason=insight.get("impact_reason"),
        title=news[0].title if news else (analysis or {}).get("summary") or news_id,
        headline=headline, published_at=news[0].published_at if news else None, news=news,
        event_summary=(analysis or {}).get("summary"), sections=sections, provenance_counts=dict(counts),
        has_bank_view=bool(sections["bank_view"]), matched_factors=list(matched_factors),
        next_action=NEXT_ACTION_BY_IMPACT.get(insight["impact"]),
        sections_order=list(sections), trace_id=row["trace_id"])


def _analysis(conn, news_id):
    row = storage.get_event_analysis(conn, news_id)
    return row["analysis"] if row else None


def _card(conn, row, links):
    card = build_card(row, links, _analysis(conn, row["news_id"]), _matched_factors(conn, row["trace_id"]))
    card.feedback = storage.feedback_counts(conn, row["id"])
    return card


def company_cards(conn, news_conn, company_uid, limit=20, offset=0, status="ready", role=None):
    hidden = storage.hidden_insights(conn, company_uid, role)
    rows = [row for row in storage.company_feed(conn, company_uid, limit=FEED_WINDOW, status=status)
            if row["id"] not in hidden]
    links = news_links(news_conn, [row["news_id"] for row in rows])
    result = [_card(conn, row, links) for row in rows]
    return (rank(result, role) if role else result)[offset:offset + limit]


def insight_card(conn, news_conn, insight_id, role=None):
    row = storage.get_insight(conn, insight_id)
    if row is None:
        return None
    card = _card(conn, row, news_links(news_conn, [row["news_id"]]))
    return apply_role(card, role) if role else card
