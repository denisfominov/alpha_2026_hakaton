import re
from types import SimpleNamespace

import pytest

from backend.analysis import agent, storage, tools
from backend.analysis.bank import NoBankAnalytics
from backend.analysis.match import PreparedNews
from backend.schemas import EventAnalysis, MatchedFactor, NewsMatch

UID = "U_1"


class FakeLLM:
    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def factory(self, on_call=None):
        return self

    def structured(self, messages, schema, role="general", prompt=None, purpose=None, **params):
        self.calls.append(purpose)
        return schema.model_validate(self.replies[purpose].pop(0))

    def model(self, role):
        return "fake"

    def close(self):
        pass


def draft(relevance, news_id="N_1"):
    claim = {"text": "event happened", "provenance": "fact", "sources": [{"kind": "news", "ref": news_id}]}
    return {"relevance": relevance, "impact": "medium", "impact_reason": "reason", "what_happened": [claim],
            "why_it_matters": [{**claim, "provenance": "model"}]}


def match(news_id):
    factor = MatchedFactor(factor="key_rate", contribution=1.0, news_weight=1.0, company_weight=1.0, idf=1.0,
                           scope="company", provenance="fact")
    return NewsMatch(news_id=news_id, company_uid=UID, score=1.0, title="title", source="source", freshness=1.0,
                     factors=[factor])


def news(news_id):
    return PreparedNews(item={"news_id": news_id, "title": "title", "summary": "text", "source": "source"},
                        sources=["source"], factors={}, freshness=1.0, bonus=0.0)


ANALYSIS = EventAnalysis(business_relevance=0.8, summary="summary", event_type="other", scope="macro",
                         horizon="short")


@pytest.fixture
def results(monkeypatch):
    found = {}

    def call(ctx, name, args):
        if name in found:
            return found[name](args)
        return {"uid": UID, "source": {"kind": "company_field", "ref": UID}}

    monkeypatch.setattr(tools, "call", call)
    return found


@pytest.fixture
def conn(tmp_path, results):
    connection = storage.connect(tmp_path / "insights.db")
    yield connection
    connection.close()


def context(*ids):
    return tools.AgentContext(profiles=None, news=[news(i) for i in ids], bank=NoBankAnalytics())


def test_relevant_insight_is_ready(conn):
    llm = FakeLLM({"plan": [{"goal": "goal"}], "write_insight": [draft(0.8)]})
    insight_id, _, status = agent.personalize(match("N_1"), news("N_1"), ANALYSIS, context("N_1"), conn, llm.factory)
    assert status == "ready"
    assert [row["id"] for row in storage.company_feed(conn, UID)] == [insight_id]


def test_low_relevance_insight_is_hidden_without_rewrite(conn):
    llm = FakeLLM({"plan": [{"goal": "goal"}], "write_insight": [draft(0.2)]})
    insight_id, _, status = agent.personalize(match("N_1"), news("N_1"), ANALYSIS, context("N_1"), conn, llm.factory)
    assert status == "low_relevance"
    assert llm.calls == ["plan", "write_insight"]
    assert storage.company_feed(conn, UID) == []
    assert "relevance" in steps(conn, insight_id)


def test_only_shown_insights_count_towards_the_limit(conn, monkeypatch):
    monkeypatch.setattr(agent, "analyze_event", lambda news, llm, conn: ANALYSIS)
    matcher = SimpleNamespace(for_company=lambda uid, prepared, limit: [match("N_1"), match("N_2"), match("N_3")])
    llm = FakeLLM({"plan": [{"goal": "goal"}] * 3, "write_insight": [draft(0.2, "N_1"), draft(0.9, "N_2")]})
    done = agent.analyze_company(UID, context("N_1", "N_2", "N_3"), matcher, conn, limit=1, llm_factory=llm.factory,
                                 workers=1)
    assert [status for status, _ in done] == ["new"]
    assert storage.get_insight(conn, done[0][1])["news_id"] == "N_2"


def steps(conn, insight_id):
    trace = storage.get_trace(conn, storage.get_insight(conn, insight_id)["trace_id"])
    return [step["name"] for step in trace["steps"]]


def test_bank_search_is_repeated_with_event_factors_when_the_plan_found_nothing(conn, results):
    passage = [{"id": "doc:p1:1", "text": "bank view", "source": {"kind": "alfa_analytics", "ref": "doc:p1:1"}}]
    results["bank_analytics"] = lambda args: passage if args.get("factors") else []
    bank_claim = {"text": "bank says", "provenance": "bank",
                  "sources": [{"kind": "alfa_analytics", "ref": "doc:p1:1"}]}
    llm = FakeLLM({"plan": [{"goal": "goal", "tool_calls": [{"name": "bank_analytics", "args": {"query": "rate"}}]}],
                   "write_insight": [{**draft(0.8), "bank_view": [bank_claim]}]})
    ctx = tools.AgentContext(profiles=None, news=[], bank=SimpleNamespace(name="fake"))
    insight_id, insight, status = agent.personalize(match("N_1"), news("N_1"), ANALYSIS, ctx, conn, llm.factory)
    assert status == "ready" and insight.bank_view
    assert "bank_analytics_retry" in steps(conn, insight_id)


def test_failed_check_makes_the_agent_collect_more_data_before_rewriting(conn, results):
    results["group_profile"] = lambda args: {"group_id": "G1", "source": {"kind": "group", "ref": "G1"}}
    group_claim = {"text": "the group is large", "provenance": "fact", "sources": [{"kind": "group", "ref": "G1"}]}
    first = {**draft(0.8), "why_it_matters": [group_claim]}
    llm = FakeLLM({"plan": [{"goal": "goal"}], "write_insight": [first],
                   "replan": [{"goal": "group data", "tool_calls": [{"name": "group_profile", "args": {"uid": UID}}]}],
                   "rewrite_insight": [first]})
    insight_id, _, status = agent.personalize(match("N_1"), news("N_1"), ANALYSIS, context("N_1"), conn, llm.factory)
    assert llm.calls == ["plan", "write_insight", "replan", "rewrite_insight"]
    assert status == "ready"
    assert "group_profile" in steps(conn, insight_id)


class NewsAwareLLM(FakeLLM):
    def structured(self, messages, schema, role="general", prompt=None, purpose=None, **params):
        self.calls.append(purpose)
        if purpose == "plan":
            return schema.model_validate({"goal": "goal"})
        return schema.model_validate(draft(0.9, re.search(r"N_\d", messages[-1]["content"]).group(0)))


def test_news_are_analyzed_in_parallel_and_the_result_keeps_the_limit(conn, monkeypatch):
    monkeypatch.setattr(agent, "analyze_event", lambda news, llm, conn: ANALYSIS)
    matcher = SimpleNamespace(for_company=lambda uid, prepared, limit: [match("N_1"), match("N_2"), match("N_3")])
    llm = NewsAwareLLM({})
    done = agent.analyze_company(UID, context("N_1", "N_2", "N_3"), matcher, conn, limit=2, llm_factory=llm.factory)
    assert [status for status, _ in done] == ["new", "new"]
    assert len({insight_id for _, insight_id in done}) == 2
    assert llm.calls.count("write_insight") <= 3
