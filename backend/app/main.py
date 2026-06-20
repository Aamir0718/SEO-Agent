from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import structlog

from app.core.config import settings
from app.core.database import init_db
from app.api.routes import projects, agent, voice, websocket, shopify

log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("aamir_starting", env=settings.ENVIRONMENT)
    await init_db()
    log.info("database_ready")
    yield
    log.info("aamir_shutdown")


app = FastAPI(
    title="AAMIR — Autonomous AI SEO Operator",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(projects.router, prefix="/api")
app.include_router(agent.router, prefix="/api")
app.include_router(voice.router, prefix="/api")
app.include_router(shopify.router, prefix="/api")
app.include_router(websocket.router)


@app.get("/health")
async def health():
    return {"status": "operational", "agent": "AAMIR", "version": "1.0.0"}
