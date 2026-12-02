from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import Base, engine
from app.storage import ensure_bucket
from app.system_routes import router as system_router
from app.project_routes import router as project_router
from app.asset_routes import router as asset_router
from app.ai_routes import router as ai_router
from app.creative_director_routes import router as creative_director_router
from app.storyboard_routes import router as storyboard_router
from app.script_routes import router as script_router
from app.art_direction_routes import router as art_direction_router
from app.image_generation_routes import router as image_generation_router
from app.image_upload_routes import router as image_upload_router
from app.character_sheet_routes import router as character_sheet_router
from app.speech_routes import router as speech_router
from app.asset_approval_routes import router as asset_approval_router
from app.animation_routes import router as animation_router
from app.animation_qc_routes import router as animation_qc_router
from app.episode_routes import router as episode_router
from app.style_reference_routes import router as style_reference_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Local development bootstrap only.
    Base.metadata.create_all(bind=engine)
    ensure_bucket()
    yield

app = FastAPI(
    title="AI Animation Studio API",
    description="Core backend for AI Animation Studio",
    version="0.4.0",
    lifespan=lifespan,
)

frontend_origins = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=frontend_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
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
    image_upload_router,
    character_sheet_router,
    speech_router,
    asset_approval_router,
    animation_router,
    animation_qc_router,
    episode_router,
    style_reference_router,
):
    app.include_router(router)
