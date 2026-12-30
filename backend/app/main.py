"""FastAPI application entrypoint for ClauseLens AI."""

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import documents, exports, health, playbook, reviews, samples
from app.config import get_settings
from app.services.session_store import InMemorySessionStore
from app.services.sqlite_store import SQLiteSessionStore

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s - %(message)s",
)
logger = logging.getLogger("clauselens")


def create_app() -> FastAPI:
    """Application factory enabling clean testing and configuration."""
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Intelligent Contract Review & Policy Intelligence API. "
            "Evaluation prototype — does not provide legal advice."
        ),
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    # Configure CORS for separate local frontend/backend development servers.
    allowed_origins = {
        settings.frontend_url,
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    }
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(allowed_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Persist review sessions across restarts using lightweight SQLite (built-in sqlite3).
    try:
        app.state.session_store = SQLiteSessionStore(
            db_path=settings.resolved_review_db_path,
            retention_days=settings.review_retention_days,
        )
    except Exception:
        logger.warning("Falling back to InMemorySessionStore (SQLite unavailable).")
        app.state.session_store = InMemorySessionStore()
    app.state.ai_provider_verified = False

    # Register API routes.
    app.include_router(health.router, prefix="/api")
    app.include_router(samples.router, prefix="/api")
    app.include_router(playbook.router, prefix="/api")
    app.include_router(documents.router, prefix="/api")
    app.include_router(reviews.router, prefix="/api")
    app.include_router(exports.router, prefix="/api")

    # Single-service deployment support: serve compiled React frontend if present.
    dist_dir: Path = settings.frontend_dist_dir
    if dist_dir.is_dir() and (dist_dir / "index.html").is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount(
                "/assets",
                StaticFiles(directory=str(assets_dir)),
                name="frontend-assets",
            )

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            # Do not mask missing API endpoints with index.html.
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found.")
            candidate = (dist_dir / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and dist_dir.resolve() in candidate.parents
            ):
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    logger.info(
        "Initialized %s v%s (env=%s, ai_configured=%s)",
        settings.app_name,
        settings.app_version,
        settings.app_env,
        settings.ai_provider_configured,
    )
    return app


app = create_app()
