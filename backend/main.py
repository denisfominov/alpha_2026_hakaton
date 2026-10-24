import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.api.routes import router
from backend.company.load import load
from backend.company.profile import ProfileBuilder

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.data = load()
    app.state.profiles = ProfileBuilder(app.state.data)
    yield


app = FastAPI(title="Alfa Insights", version="0.1.0", lifespan=lifespan)
app.include_router(router, prefix="/api")
