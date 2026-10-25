import json

from backend.analysis import check, storage, tools
from backend.analysis.bank import NoBankAnalytics, get_source
from backend.interpret import cards
from backend.interpret.roles import roles
from backend.llm import prompts
from backend.llm.client import LLM
from backend.schemas import AnswerDraft, ClaimView, InsightAnswer, Provenance

ROLE = "reasoning"
MAX_TOKENS = 2500
HISTORY = 5
MAX_TEXT_CHARS = 4000
BASE_TOOLS = ("company_profile", "sensitivities", "group_profile", "counterparties")
DEFAULT_READER = "company executive"


def _json(value):
    return json.dumps(value, ensure_ascii=False, default=str, indent=1)


def _news_text(news_conn, news_id):
    rows = news_conn.execute("SELECT title, summary, body FROM news_items WHERE group_id = ? OR id = ?",
                             (news_id, news_id)).fetchall()
    if not rows:
        return news_id, ""
    main = max(rows, key=lambda r: len(r["summary"] or "") + len(r["body"] or ""))
    text = "\n".join(part for part in (main["summary"], main["body"]) if part)
    return main["title"], text[:MAX_TEXT_CHARS]


def _history(conn, insight_id):
    items = storage.insight_questions(conn, insight_id)[-HISTORY:]
    return "\n".join(f"Вопрос: {i['question']}\nОтвет: {i['answer']['answer']}" for i in items) or "нет"


def _verify(draft, allowed, numbers):
    issues = []
    kept = []
    for claim in draft.claims:
        claim.sources = [s for s in claim.sources if (s.kind, s.ref) in allowed]
        if not claim.sources:
            issues.append(f"claim without a valid source removed: {claim.text[:80]}")
            continue
        if claim.provenance == Provenance.BANK and not any(s.kind == check.BANK_SOURCE_KIND for s in claim.sources):
            claim.provenance = Provenance.MODEL
            issues.append(f"bank provenance without bank analytics changed to model: {claim.text[:80]}")
        if claim.provenance == Provenance.HYPOTHESIS and claim.confidence is None:
            claim.confidence = check.DEFAULT_HYPOTHESIS_CONFIDENCE
        kept.append(claim)
    draft.claims = kept
    texts = [draft.answer, *(c.text for c in draft.claims)]
    unknown = sorted(set().union(*(check.numbers_in(t) for t in texts)) - numbers - check.SMALL_NUMBERS)
    if unknown:
        issues.append(f"numbers not found in the data: {', '.join(unknown)}")
    return draft, issues


def answer_question(conn, news_conn, profiles, insight_id, question, role=None, llm_factory=LLM, bank=None):
    row = storage.get_insight(conn, insight_id)
    if row is None:
        raise LookupError(f"insight {insight_id} not found")
    uid, news_id = row["company_uid"], row["news_id"]
    previous = storage.get_trace(conn, row["trace_id"]) if row["trace_id"] else None
    gathered = {s["name"]: s["output"] for s in (previous or {}).get("steps", [])
                if s["kind"] == "tool" and s["output"] is not None}
    match = storage.trace_output(conn, row["trace_id"], "match") if row["trace_id"] else None
    analysis_row = storage.get_event_analysis(conn, news_id)
    analysis = analysis_row["analysis"] if analysis_row else {}
    title, text = _news_text(news_conn, news_id)

    trace = storage.Trace(conn, uid, news_id)
    llm = llm_factory(on_call=trace.llm_hook())
    try:
        trace.step("input", "question", input={"insight_id": insight_id, "question": question, "role": role})
        bank = bank or get_source()
        ctx = tools.AgentContext(profiles=profiles, news=[], bank=bank)
        for name in BASE_TOOLS:
            if name not in gathered:
                gathered[name] = trace.run("tool", name, lambda: tools.call(ctx, name, {"uid": uid}),
                                           input={"uid": uid})
        if not isinstance(bank, NoBankAnalytics):
            factors = [f["factor"] for f in (match or {}).get("factors", [])]
            args = {"query": question, "factors": factors}
            gathered["bank_analytics:question"] = trace.run("tool", "bank_analytics",
                                                            lambda: tools.call(ctx, "bank_analytics", args), input=args)

        prompt = prompts.get("insight_ask")
        reader = roles()[role]["reader"] if role else DEFAULT_READER
        content = prompt.render(role=reader, history=_history(conn, insight_id), question=question,
                                insight=_json(row["insight"]), news_id=news_id, title=title, text=text,
                                event=_json(analysis), context=_json(gathered))
        draft = trace.run("llm", "answer", lambda: llm.structured(
            [{"role": "user", "content": content}], AnswerDraft, role=ROLE, prompt=prompt, purpose="answer",
            max_tokens=MAX_TOKENS))

        allowed = check.collect_sources(gathered) | check.collect_sources(row["insight"]) | \
            {("news", news_id), ("event_analysis", news_id)}
        numbers = check.context_numbers(title, text, analysis, gathered, row["insight"])
        draft, issues = _verify(draft, allowed, numbers)
        trace.step("check", "verify", output={"issues": issues})

        stored = {**draft.model_dump(mode="json"), "issues": issues}
        answer_id, created_at = storage.save_answer(conn, insight_id, question, stored, role=role, trace_id=trace.id)
        trace.step("output", "saved_answer", output={"answer_id": answer_id})
        trace.finish()
    except Exception as e:
        trace.finish("failed", str(e)[:500])
        raise
    finally:
        llm.close()
    return to_view(news_conn, {"id": answer_id, "insight_id": insight_id, "question": question, "role": role,
                               "created_at": created_at, "trace_id": trace.id, "answer": stored}, news_id)


def to_view(news_conn, item, news_id):
    links = cards.news_links(news_conn, [news_id])
    answer = item["answer"]
    return InsightAnswer(
        id=item["id"], insight_id=item["insight_id"], question=item["question"], role=item["role"],
        created_at=item["created_at"], answer=answer["answer"], answerable=answer.get("answerable", True),
        claims=[ClaimView(text=c["text"], provenance=c["provenance"], confidence=c.get("confidence"),
                          sources=[cards.source_view(s, links, news_id) for s in c.get("sources", [])])
                for c in answer.get("claims", [])],
        follow_up=answer.get("follow_up", []), issues=answer.get("issues", []), trace_id=item["trace_id"])


def history(conn, news_conn, insight_id):
    row = storage.get_insight(conn, insight_id)
    if row is None:
        raise LookupError(f"insight {insight_id} not found")
    return [to_view(news_conn, item, row["news_id"]) for item in storage.insight_questions(conn, insight_id)]
