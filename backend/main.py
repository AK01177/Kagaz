import os

from dotenv import load_dotenv

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from api.health import router as health_router
from api.documents import router as documents_router
from api.auth import router as auth_router
from api.policies import router as policies_router
from app.api.routes.admin import router as admin_router
from app.api.routes.assistant import router as assistant_router
from app.api.routes.notifications import router as notifications_router
from app.api.routes.policies import router as policies_retrieval_router
from app.api.routes.policy_validation import router as policy_validation_router
from app.api.routes.workflow import audit_router, router as workflow_router

load_dotenv()

# The interactive API docs list every route, so they are off unless switched on (for local development).
_show_docs = os.getenv("ENABLE_API_DOCS", "").strip().lower() == "true"

app = FastAPI(
    title="Kagaz API",
    description="Backend API for the Kagaz AI Document Workflow System",
    version="1.0.0",
    docs_url="/docs" if _show_docs else None,
    redoc_url="/redoc" if _show_docs else None,
    openapi_url="/openapi.json" if _show_docs else None,
)


cors_origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:3000,http://localhost:3001,http://127.0.0.1:3000,http://127.0.0.1:3001",
    ).split(",")
    if origin.strip()
]

if os.getenv("ENVIRONMENT", "development").lower() == "production":
    # Fail at startup instead of running half-configured or with insecure origins.
    missing = [n for n in ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_ANON_KEY") if not os.getenv(n)]
    if missing:
        raise RuntimeError(f"Missing required environment variables: {', '.join(missing)}")
    insecure = [o for o in cors_origins if not o.startswith("https://")]
    if not cors_origins or insecure:
        raise RuntimeError(f"CORS_ALLOWED_ORIGINS must be https URLs in production, got: {insecure or 'nothing'}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(health_router)
app.include_router(documents_router)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(policies_retrieval_router)
app.include_router(policies_router)
app.include_router(policy_validation_router)
app.include_router(workflow_router)
app.include_router(audit_router)
app.include_router(assistant_router)
app.include_router(notifications_router)


@app.exception_handler(HTTPException)
async def http_error_handler(request, exc):
    error = exc.detail if isinstance(exc.detail, dict) else {
        "code": "HTTP_ERROR", "message": str(exc.detail),
    }
    return JSONResponse(status_code=exc.status_code, content={"error": error}, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc):
    return JSONResponse(status_code=422, content={"error": {
        "code": "VALIDATION_ERROR", "message": "The request contains invalid or missing fields.",
    }})
