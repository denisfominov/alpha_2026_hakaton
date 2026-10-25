from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query, Request

from backend.analysis import storage, tools
from backend.analysis.agent import analyze_company
from backend.analysis.bank import get_source
from backend.analysis.jobs import JobRejected
from backend.api.routes import _matcher
from backend.news import store

router = APIRouter()


def _company(request, uid):
    matcher = _matcher(request)
    if uid not in matcher:
        raise HTTPException(404, f"company {uid} is not an active client of a large group")
    return matcher


@router.get("/companies/{uid}/feed")
def company_feed(uid: str, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                 status: str = Query("ready")):
    with closing(storage.connect()) as conn:
        return storage.company_feed(conn, uid, limit=limit, offset=offset, status=status)


@router.get("/insights/{insight_id}")
def insight(insight_id: str):
    with closing(storage.connect()) as conn:
        row = storage.get_insight(conn, insight_id)
    if row is None:
        raise HTTPException(404, f"insight {insight_id} not found")
    return row


@router.get("/insights/{insight_id}/trace")
def insight_trace(insight_id: str):
    with closing(storage.connect()) as conn:
        row = storage.get_insight(conn, insight_id)
        if row is None:
            raise HTTPException(404, f"insight {insight_id} not found")
        trace = storage.get_trace(conn, row["trace_id"]) if row["trace_id"] else None
    if trace is None:
        raise HTTPException(404, f"trace for insight {insight_id} not found")
    return trace


@router.get("/news/{news_id}/analysis")
def news_analysis(news_id: str):
    with closing(storage.connect()) as conn:
        row = storage.get_event_analysis(conn, news_id)
    if row is None:
        raise HTTPException(404, f"news {news_id} has not been analysed")
    return row


@router.post("/companies/{uid}/analyze", status_code=202)
def analyze(uid: str, request: Request, limit: int = Query(3, ge=1, le=10), days: float = Query(3, gt=0, le=30),
            force: bool = False):
    matcher = _company(request, uid)
    with closing(store.connect()) as conn:
        items = store.recent_items(conn, days=days)
    ctx = tools.AgentContext(profiles=request.app.state.profiles, news=matcher.prepare(items), bank=get_source())

    def work():
        with closing(storage.connect()) as conn:
            return analyze_company(uid, ctx, matcher, conn, limit=limit, force=force)

    try:
        job = request.app.state.jobs.start(uid, {"limit": limit, "days": days, "force": force}, work)
    except JobRejected as e:
        raise HTTPException(409, str(e)) from e
    return asdict(job)


@router.get("/jobs/{job_id}")
def job_status(job_id: str, request: Request):
    job = request.app.state.jobs.get(job_id)
    if job is None:
        raise HTTPException(404, f"job {job_id} not found")
    return asdict(job)


@router.get("/llm/usage")
def llm_usage(hours: float = Query(24, gt=0, le=24 * 30)):
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    with closing(storage.connect()) as conn:
        return {"since": since, "models": storage.usage(conn, since)}
