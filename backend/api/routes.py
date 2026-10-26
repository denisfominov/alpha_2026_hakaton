from contextlib import closing

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from backend.analysis.match import Matcher
from backend.bank.documents import bank_dir, load_catalog
from backend.news import store
from backend.schemas import CompanyProfile, NewsMatch

router = APIRouter()

SUMMARY_COLUMNS = ["SYNTHETIC_U", "GROUP_ID", "CL_TYPE", "MAINOKVED_CODE", "MAINOKVED_NAME", "REGION",
                   "REVENUE_COMPANY", "GROUP_REVENUE", "IS_LARGE"]


def _records(frame):
    return frame.astype(object).where(frame.notna(), None).to_dict(orient="records")


def _own(request):
    user = getattr(request.state, "user", None)
    return None if user is None else set(user.companies)


@router.get("/health")
def health(request: Request):
    data = request.app.state.data
    return {"status": "ok", "companies": len(data.companies), "links": len(data.links),
            "payments": len(data.payments)}


@router.get("/data/report")
def data_report(request: Request):
    return [{"what": what, "count": n} for what, n in request.app.state.data.report]


@router.get("/companies")
def companies(request: Request,
              large: bool | None = None,
              clients_only: bool = True,
              okved: str | None = Query(None, description="OKVED code prefix, e.g. 46 or 46.51"),
              region: str | None = None,
              limit: int = Query(50, ge=1, le=500),
              offset: int = Query(0, ge=0)):
    frame = request.app.state.data.companies
    if (own := _own(request)) is not None:
        frame = frame[frame.index.isin(own)]
    if clients_only:
        frame = frame[frame["IS_CLIENT"]]
    if large is not None:
        frame = frame[frame["IS_LARGE"] == large]
    if okved:
        frame = frame[frame["MAINOKVED_CODE"].str.startswith(okved, na=False)]
    if region:
        frame = frame[frame["REGION"] == region]
    frame = frame.sort_values(["GROUP_REVENUE", "REVENUE_COMPANY"], ascending=False, na_position="last")
    return {"total": len(frame), "items": _records(frame[SUMMARY_COLUMNS].iloc[offset:offset + limit])}


@router.get("/companies/{uid}")
def company(uid: str, request: Request):
    companies = request.app.state.data.companies
    if uid not in companies.index:
        raise HTTPException(404, f"company {uid} not found")
    return _records(companies.loc[[uid]])[0]


@router.get("/companies/{uid}/profile", response_model=CompanyProfile)
def company_profile(uid: str, request: Request):
    profiles = request.app.state.profiles
    if uid not in profiles:
        raise HTTPException(404, f"company {uid} not found")
    return profiles.build(uid)


@router.get("/reference")
def reference(request: Request):
    return request.app.state.reference


@router.get("/index")
def index_status(request: Request):
    index = request.app.state.index
    if index is None:
        return {"ready": False}
    return {"ready": True, "built_at": index.built_at, "companies": index.companies,
            "entries": len(index.entries), "factors": index.factor_stats()}


@router.get("/index/factors/{factor:path}")
def index_factor(factor: str, request: Request, limit: int = Query(50, ge=1, le=1000)):
    index = request.app.state.index
    if index is None:
        raise HTTPException(503, "index is still being built")
    postings = index.lookup(factor)
    if postings.empty:
        raise HTTPException(404, f"factor {factor} not found")
    if (own := _own(request)) is not None:
        postings = postings[postings["uid"].isin(own)]
    top = postings.sort_values("weight", ascending=False).head(limit)
    return {"factor": factor, "companies": int(index.df[factor]), "idf": float(index.idf[factor]),
            "items": top.astype(object).where(top.notna(), None).to_dict(orient="records")}


def _matcher(request):
    index = request.app.state.index
    if index is None:
        raise HTTPException(503, "index is still being built")
    matcher = getattr(request.app.state, "matcher", None)
    if matcher is None or matcher.index is not index:
        matcher = request.app.state.matcher = Matcher(index)
    return matcher


@router.get("/companies/{uid}/matches", response_model=list[NewsMatch])
def company_matches(uid: str, request: Request,
                    days: float = Query(3, gt=0, le=30),
                    limit: int = Query(20, ge=1, le=200),
                    min_score: float = Query(0.3, ge=0)):
    matcher = _matcher(request)
    if uid not in matcher:
        raise HTTPException(404, f"company {uid} is not an active client of a large group")
    with closing(store.connect()) as conn:
        items = store.recent_items(conn, days=days)
    return matcher.for_company(uid, matcher.prepare(items), limit=limit, min_score=min_score)


@router.get("/bank/documents/{document_id}/pdf")
def bank_document(document_id: str):
    entry = next((d for d in load_catalog() if d["id"] == document_id), None)
    path = bank_dir() / entry["file"] if entry else None
    if path is None or not path.is_file():
        raise HTTPException(404, f"document {document_id} not found")
    return FileResponse(path, media_type="application/pdf")
