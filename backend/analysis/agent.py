import argparse
import json
import logging
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing

from backend.analysis import check, storage, tools
from backend.analysis.bank import NoBankAnalytics, get_source
from backend.analysis.event import analyze_event
from backend.analysis.match import Matcher
from backend.llm import prompts
from backend.llm.client import LLM, LLMError
from backend.schemas import AgentPlan, Insight, InsightDraft

PLAN_ROLE = "general"
WRITE_ROLE = "reasoning"
MAX_TOOL_CALLS = 6
MAX_EXTRA_CALLS = 3
MIN_BUSINESS_RELEVANCE = 0.3
MIN_RELEVANCE = 0.4
CANDIDATES_PER_INSIGHT = 4
WORKERS = 3
MAX_TEXT_CHARS = 4000
WRITE_MAX_TOKENS = 4000
MAX_REWRITES = 1
MISSING_DATA = {"no_sources", "empty_section", "fact_without_fact_source", "bank_provenance"}

log = logging.getLogger("agent")


def _json(value):
    return json.dumps(value, ensure_ascii=False, default=str, indent=1)


def _matched(match):
    return _json([{"factor": f.factor, "contribution": f.contribution, "company_weight": f.company_weight,
                   "scope": f.scope, "provenance": f.provenance, "news_hits": f.news_hits} for f in match.factors])


def _text(item):
    text = "\n".join(part for part in (item.get("summary"), item.get("body")) if part)
    return (text or item["title"])[:MAX_TEXT_CHARS]


def _date(item):
    return item.get("published_at") or item.get("fetched_at") or "unknown"


def _run_tools(trace, ctx, calls, gathered):
    for tool_call in calls:
        key = tool_call.name if tool_call.name not in gathered else f"{tool_call.name}:{len(gathered)}"
        try:
            gathered[key] = trace.run("tool", tool_call.name, lambda: tools.call(ctx, tool_call.name, tool_call.args),
                                      input=tool_call.args)
        except tools.ToolError as e:
            log.warning("tool call skipped: %s", e)


def _has_bank(gathered):
    return any(kind == check.BANK_SOURCE_KIND for kind, _ in check.collect_sources(gathered))


def personalize(match, news, analysis, ctx, conn, llm_factory=LLM):
    uid, news_id = match.company_uid, match.news_id
    trace = storage.Trace(conn, uid, news_id)
    llm = llm_factory(on_call=trace.llm_hook())
    try:
        trace.step("input", "match", output=match)
        trace.step("input", "event_analysis", output=analysis)
        matched_factors = [f.factor for f in match.factors]
        gathered = {
            "company_profile": trace.run("tool", "company_profile", lambda: tools.call(ctx, "company_profile",
                                                                                        {"uid": uid}),
                                         input={"uid": uid}),
            "sensitivities": trace.run("tool", "sensitivities", lambda: tools.call(
                ctx, "sensitivities", {"uid": uid, "factors": matched_factors}),
                input={"uid": uid, "factors": matched_factors}),
        }
        event_json, matched_json = _json(analysis.model_dump(mode="json")), _matched(match)

        plan_prompt = prompts.get("agent_plan")
        plan = trace.run("llm", "plan", lambda: llm.structured(
            [{"role": "user", "content": plan_prompt.render(
                max_calls=MAX_TOOL_CALLS, uid=uid, tools=tools.describe(), event=event_json, matched=matched_json,
                context=_json(gathered))}],
            AgentPlan, role=PLAN_ROLE, prompt=plan_prompt, purpose="plan"))
        _run_tools(trace, ctx, plan.tool_calls[:MAX_TOOL_CALLS], gathered)
        if not _has_bank(gathered) and not isinstance(ctx.bank, NoBankAnalytics):
            args = {"query": analysis.summary,
                    "factors": sorted({effect.factor for effect in analysis.effects} | set(matched_factors))}
            gathered["bank_analytics:retry"] = trace.run("tool", "bank_analytics_retry", lambda: tools.call(
                ctx, "bank_analytics", args), input=args)

        write_prompt = prompts.get("insight_write")
        draft = trace.run("llm", "write_insight", lambda: llm.structured(
            [{"role": "user", "content": write_prompt.render(
                news_id=news_id, published_at=_date(news.item), title=news.item["title"], text=_text(news.item),
                event=event_json, matched=matched_json, context=_json(gathered))}],
            InsightDraft, role=WRITE_ROLE, prompt=write_prompt, purpose="write_insight", max_tokens=WRITE_MAX_TOKENS))

        def evidence():
            return (check.collect_sources(gathered) | {("news", news_id), ("event_analysis", news_id)},
                    check.context_numbers(news.item["title"], _text(news.item), analysis.model_dump(mode="json"),
                                          gathered))

        allowed, numbers = evidence()
        draft, report = check.verify(draft, allowed, numbers)
        trace.step("check", "verify", output=report.summary())
        relevant = draft.relevance >= MIN_RELEVANCE
        fix_prompt, replan_prompt = prompts.get("insight_fix"), prompts.get("agent_replan")
        for attempt in range(MAX_REWRITES if relevant else 0):
            if report.ok:
                break
            issues = "\n".join(f"- {i.text()}" for i in report.issues)
            if any(i.kind in MISSING_DATA for i in report.issues):
                replan = trace.run("llm", "replan", lambda: llm.structured(
                    [{"role": "user", "content": replan_prompt.render(
                        max_calls=MAX_EXTRA_CALLS, uid=uid, issues=issues, tools=tools.describe(), event=event_json,
                        matched=matched_json, context=_json(gathered))}],
                    AgentPlan, role=PLAN_ROLE, prompt=replan_prompt, purpose="replan"))
                _run_tools(trace, ctx, replan.tool_calls[:MAX_EXTRA_CALLS], gathered)
                allowed, numbers = evidence()
            previous = draft
            draft = trace.run("llm", "rewrite_insight", lambda: llm.structured(
                [{"role": "user", "content": fix_prompt.render(
                    issues=issues,
                    draft=_json(previous.model_dump(mode="json")), news_id=news_id, published_at=_date(news.item),
                    title=news.item["title"], text=_text(news.item), event=event_json, context=_json(gathered))}],
                InsightDraft, role=WRITE_ROLE, prompt=fix_prompt, purpose="rewrite_insight",
                max_tokens=WRITE_MAX_TOKENS))
            draft, report = check.verify(draft, allowed, numbers)
            trace.step("check", f"verify_after_rewrite_{attempt + 1}", output=report.summary())
        status = "ready"
        if not report.ok:
            draft, complete = check.drop_failed(draft, report)
            status = "ready" if complete else "needs_review"
            trace.step("check", "drop_failed", output={"status": status, "dropped": [i.text() for i in report.issues]})
        if not relevant:
            status = "low_relevance"
            trace.step("check", "relevance", output={"relevance": draft.relevance, "threshold": MIN_RELEVANCE,
                                                     "status": status})

        insight = Insight(company_uid=uid, news_ids=[news_id], trace_id=trace.id, **draft.model_dump())
        insight_id = storage.save_insight(conn, insight, score=match.score, status=status)
        trace.step("output", "insight", output={"insight_id": insight_id, "status": status})
        trace.finish()
        return insight_id, insight, status
    except Exception as e:
        trace.finish("failed", str(e)[:500])
        raise
    finally:
        llm.close()


def _db_path(conn):
    return conn.execute("PRAGMA database_list").fetchone()["file"]


def _analyze(match, news, ctx, path, force, llm_factory):
    with closing(storage.connect(path)) as conn:
        existing = storage.find_insight(conn, match.company_uid, match.news_id)
        if existing and not force:
            return ("cached", existing["id"]) if existing["status"] == "ready" else None
        event_llm = llm_factory(on_call=lambda call: storage.record_llm_call(conn, call))
        try:
            analysis = analyze_event(news, event_llm, conn)
        finally:
            event_llm.close()
        if analysis.business_relevance < MIN_BUSINESS_RELEVANCE:
            log.info("skipped %s: business relevance %.2f", match.news_id, analysis.business_relevance)
            return None
        try:
            insight_id, _, status = personalize(match, news, analysis, ctx, conn, llm_factory)
        except LLMError as e:
            log.warning("insight for %s failed: %s", match.news_id, e)
            return None
        if status != "ready":
            log.info("not shown %s: %s", match.news_id, status)
            return None
        return "new", insight_id


def analyze_company(uid, ctx, matcher, conn, limit=3, force=False, llm_factory=LLM, workers=WORKERS):
    queue = deque(matcher.for_company(uid, ctx.news, limit=limit * CANDIDATES_PER_INSIGHT))
    news_by_id = {n.item["news_id"]: n for n in ctx.news}
    path = _db_path(conn)
    results, running = [], set()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while len(results) < limit and (queue or running):
            while queue and len(running) < workers:
                match = queue.popleft()
                running.add(pool.submit(_analyze, match, news_by_id[match.news_id], ctx, path, force, llm_factory))
            done, running = wait(running, return_when=FIRST_COMPLETED)
            results += [result for result in (future.result() for future in done) if result]
    return results[:limit]


if __name__ == "__main__":
    from backend.company import db
    from backend.company.index import load_or_build
    from backend.company.profile import ProfileBuilder
    from backend.news import store

    parser = argparse.ArgumentParser(description="Generate insights for a company")
    parser.add_argument("uid")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--days", type=float, default=3)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    data = db.open_case()
    profiles = ProfileBuilder(data)
    with closing(db.connect()) as company_conn:
        index = load_or_build(data, ProfileBuilder(data), company_conn)
    with closing(store.connect()) as news_conn:
        items = store.recent_items(news_conn, days=args.days)
    matcher = Matcher(index)
    ctx = tools.AgentContext(profiles=profiles, news=matcher.prepare(items), bank=get_source())
    with closing(storage.connect()) as conn:
        for status, insight_id in analyze_company(args.uid, ctx, matcher, conn, limit=args.limit, force=args.force):
            row = storage.get_insight(conn, insight_id)
            insight = row["insight"]
            print(f"\n[{status}] {insight_id} score={row['score']} impact={insight['impact']} "
                  f"relevance={insight['relevance']}")
            for section in ("what_happened", "why_it_matters", "risks", "opportunities", "actions", "bank_view"):
                for claim in insight[section]:
                    print(f"  {section:15} [{claim['provenance']}] {claim['text']}")
