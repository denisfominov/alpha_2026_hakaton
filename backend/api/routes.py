from fastapi import APIRouter, HTTPException, Request

from ..company.profile import company_profile

router = APIRouter()


@router.get("/health")
def health(request: Request):
    data = request.app.state.data
    return {
        "status": "ok",
        "companies": len(data.companies),
        "clients": int(data.companies["IS_CLIENT"].sum()),
        "links": len(data.links),
    }


@router.get("/companies/{uid}")
def company(uid: str, request: Request):
    data = request.app.state.data
    if uid not in data.companies.index:
        raise HTTPException(status_code=404, detail="company not found")
    return company_profile(data, uid)
