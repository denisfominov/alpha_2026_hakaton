import logging
import threading
from contextlib import asynccontextmanager, closing

from fastapi import FastAPI

from backend.analysis.jobs import JobManager
from backend.api import auth, insights, presentation
from backend.api.routes import router
from backend.auth.guard import require_login
from backend.company import db
from backend.company.index import load_or_build, reference
from backend.company.profile import ProfileBuilder

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.data = db.open_case()
    app.state.profiles = ProfileBuilder(app.state.data)
    app.state.reference = reference(app.state.data.companies)
    app.state.index = None
    app.state.jobs = JobManager()
    threading.Thread(target=_build_index, args=(app,), name="sensitivity-index", daemon=True).start()
    yield


def _build_index(app):
    try:
        with closing(db.connect()) as conn:
            app.state.index = load_or_build(app.state.data, ProfileBuilder(app.state.data), conn)
    except Exception:
        logging.getLogger("index").exception("build failed")


app = FastAPI(title="Alfa Insights", version="0.1.0", lifespan=lifespan)
app.middleware("http")(require_login)
app.include_router(router, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(insights.router, prefix="/api")
app.include_router(presentation.router, prefix="/api")
