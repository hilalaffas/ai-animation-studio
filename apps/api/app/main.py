from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import Base, engine
from app.system_routes import router as system_router
from app.project_routes import router as project_router
from app.asset_routes import router as asset_router
from app.ai_routes import router as ai_router
from app.creative_director_routes import router as creative_director_router
from app.storyboard_routes import router as storyboard_router
from app.script_routes import router as script_router
from app.art_direction_routes import router as art_direction_router
from app.image_generation_routes import router as image_generation_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Local development bootstrap only.
    Base.metadata.create_all(bind=engine)
    yield

app = FastAPI(
    title="AI Animation Studio API",
    description="Core backend for AI Animation Studio",
    version="0.4.0",
    lifespan=lifespan,
)

for router in (
    system_router,
    project_router,
    asset_router,
    ai_router,
    creative_director_router,
    storyboard_router,
    script_router,
    art_direction_router,
    image_generation_router,
):
    app.include_router(router)
