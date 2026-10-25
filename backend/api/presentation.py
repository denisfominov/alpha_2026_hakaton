from contextlib import closing
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query, Request

from backend.analysis import storage
from backend.interpret import cards, feedback, qa
from backend.interpret.roles import roles
from backend.news import store
from backend.llm.client import LLMError
from backend.schemas import FeedbackRequest, InsightAnswer, InsightCard, NextActionRequest, QuestionRequest

router = APIRouter()


def _role(role):
    if role is not None and role not in roles():
        raise HTTPException(422, f"unknown role {role}, expected one of {', '.join(roles())}")
    return role


@router.get("/companies/{uid}/cards", response_model=list[InsightCard])
def company_cards(uid: str, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                  status: str = Query("ready"), role: str | None = None):
    role = _role(role)
    with closing(storage.connect()) as conn, closing(store.connect()) as news_conn:
        return cards.company_cards(conn, news_conn, uid, limit=limit, offset=offset, status=status, role=role)


@router.get("/insights/{insight_id}/card", response_model=InsightCard)
def insight_card(insight_id: str, role: str | None = None):
    role = _role(role)
    with closing(storage.connect()) as conn, closing(store.connect()) as news_conn:
        card = cards.insight_card(conn, news_conn, insight_id, role=role)
    if card is None:
        raise HTTPException(404, f"insight {insight_id} not found")
    return card


@router.post("/insights/{insight_id}/ask", response_model=InsightAnswer)
def ask(insight_id: str, body: QuestionRequest, request: Request):
    role = _role(body.role)
    with closing(storage.connect()) as conn, closing(store.connect()) as news_conn:
        try:
            return qa.answer_question(conn, news_conn, request.app.state.profiles, insight_id, body.question,
                                      role=role)
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except LLMError as e:
            raise HTTPException(502, f"language model error: {e}") from e


@router.get("/insights/{insight_id}/questions", response_model=list[InsightAnswer])
def questions(insight_id: str):
    with closing(storage.connect()) as conn, closing(store.connect()) as news_conn:
        try:
            return qa.history(conn, news_conn, insight_id)
        except LookupError as e:
            raise HTTPException(404, str(e)) from e


@router.post("/insights/{insight_id}/feedback", status_code=201)
def add_feedback(insight_id: str, body: FeedbackRequest):
    role = _role(body.role)
    with closing(storage.connect()) as conn:
        row = storage.get_insight(conn, insight_id)
        if row is None:
            raise HTTPException(404, f"insight {insight_id} not found")
        feedback_id = storage.add_feedback(conn, insight_id, row["company_uid"], body.kind.value, role=role,
                                           comment=body.comment, source_url=body.source_url)
        return {"id": feedback_id, "counts": storage.feedback_counts(conn, insight_id)}


@router.get("/insights/{insight_id}/feedback")
def insight_feedback(insight_id: str):
    with closing(storage.connect()) as conn:
        if storage.get_insight(conn, insight_id) is None:
            raise HTTPException(404, f"insight {insight_id} not found")
        return storage.feedback_counts(conn, insight_id)


@router.post("/insights/{insight_id}/requests", status_code=201)
def add_request(insight_id: str, body: NextActionRequest):
    role = _role(body.role)
    with closing(storage.connect()) as conn:
        row = storage.get_insight(conn, insight_id)
        if row is None:
            raise HTTPException(404, f"insight {insight_id} not found")
        return storage.add_request(conn, insight_id, row["company_uid"], body.kind.value, role=role,
                                   comment=body.comment, preferred_time=body.preferred_time)


@router.get("/companies/{uid}/requests")
def company_requests(uid: str, limit: int = Query(50, ge=1, le=200)):
    with closing(storage.connect()) as conn:
        return storage.company_requests(conn, uid, limit=limit)


@router.get("/metrics/quality")
def quality_metrics(hours: float = Query(24 * 7, gt=0, le=24 * 365)):
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    with closing(storage.connect()) as conn:
        return feedback.metrics(conn, since)

