from contextlib import closing

from fastapi import APIRouter, HTTPException, Query

from backend.analysis import storage
from backend.interpret import cards
from backend.interpret.roles import roles
from backend.news import store
from backend.schemas import InsightCard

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
