from fastapi import APIRouter, HTTPException, Query, Request

from backend.schemas import CompanyProfile

router = APIRouter()

SUMMARY_COLUMNS = ["SYNTHETIC_U", "GROUP_ID", "CL_TYPE", "MAINOKVED_CODE", "MAINOKVED_NAME", "REGION",
                   "REVENUE_COMPANY", "GROUP_REVENUE", "IS_LARGE"]


def _records(frame):
    return frame.astype(object).where(frame.notna(), None).to_dict(orient="records")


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
    top = postings.sort_values("weight", ascending=False).head(limit)
    return {"factor": factor, "companies": int(index.df[factor]), "idf": float(index.idf[factor]),
            "items": top.astype(object).where(top.notna(), None).to_dict(orient="records")}
