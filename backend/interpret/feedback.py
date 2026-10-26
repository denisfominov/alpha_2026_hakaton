from collections import Counter, defaultdict

from backend.analysis import storage

RATED = ("useful", "not_useful")
REACTIONS = ("useful", "not_useful", "hide")


def _rate(part, total):
    return round(part / total, 4) if total else None


def _usefulness(events):
    counts = Counter(e["kind"] for e in events)
    rated = counts["useful"] + counts["not_useful"]
    return {"useful": counts["useful"], "not_useful": counts["not_useful"],
            "usefulness_rate": _rate(counts["useful"], rated)}


def metrics(conn, since=None):
    events = storage.feedback_events(conn, since)
    counts = Counter(e["kind"] for e in events)
    with_feedback = {e["insight_id"] for e in events}
    opened = {e["insight_id"] for e in events if e["kind"] == "open_source"}
    questions = storage.question_counts(conn, since)
    by_role, by_impact = defaultdict(list), defaultdict(list)
    for event in events:
        if event["kind"] in RATED:
            by_role[event["role"] or "unknown"].append(event)
            by_impact[event["impact"] or "unknown"].append(event)
    requests = storage.request_counts(conn, since)
    statuses = storage.insight_status_counts(conn, since)
    steps = storage.step_counts(conn, ["write_insight", "rewrite_insight", "drop_failed"], since)
    written = steps.get("write_insight", 0)
    return {
        "since": since,
        "feedback": {
            "events": len(events),
            "insights_with_feedback": len(with_feedback),
            **_usefulness(events),
            "hide_rate": _rate(counts["hide"], sum(counts[k] for k in REACTIONS)),
            "source_open_rate": _rate(len(opened), len(with_feedback)),
            "by_role": {role: _usefulness(items) for role, items in sorted(by_role.items())},
            "by_impact": {impact: _usefulness(items) for impact, items in sorted(by_impact.items())},
        },
        "questions": {
            "total": sum(questions.values()),
            "insights_with_questions": len(questions),
            "per_insight": _rate(sum(questions.values()), len(questions)),
        },
        "next_actions": {
            "by_kind": requests,
            "requests": sum(item["requests"] for item in requests.values()),
            "action_rate": _rate(sum(item["insights"] for item in requests.values()), len(with_feedback)),
        },
        "ai_quality": {
            "insights_by_status": statuses,
            "needs_review_rate": _rate(statuses.get("needs_review", 0), sum(statuses.values())),
            "low_relevance_rate": _rate(statuses.get("low_relevance", 0), sum(statuses.values())),
            "drafts_written": written,
            "rewrite_rate": _rate(steps.get("rewrite_insight", 0), written),
            "claims_dropped_rate": _rate(steps.get("drop_failed", 0), written),
        },
    }
