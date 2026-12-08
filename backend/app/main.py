from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.api import assistant, search
from app.api.auth import router as auth_router
from app.security.dependencies import enforce_api_access
from app.security.config import auth_settings
from app.security.ai_scope import personal_ai_account
from app.services.pdf_processing_queue import recover_saved_imports_without_chunks
from app.services.publication_status_service import synchronize_publication_statuses


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await synchronize_publication_statuses()
    await recover_saved_imports_without_chunks()
    yield


app = FastAPI(
    title="Digital Scientist API",
    description="MVP научного блока проекта Цифровой учёный",
    version="0.1.0",
    lifespan=lifespan,
)

origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(auth_settings.origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)
app.include_router(auth_router, prefix="/api")
app.include_router(assistant.router, dependencies=[Depends(personal_ai_account)])
app.include_router(search.router, prefix="/api/v1", dependencies=[Depends(enforce_api_access)])


@app.exception_handler(RequestValidationError)
async def safe_validation_error(request, exc):
    if (request.url.path == '/api/ai-settings' or request.url.path.startswith('/api/ai-settings/')
            or request.url.path.rstrip('/') == '/api/users'):
        # Validation errors must not echo API keys or submitted passwords.
        return JSONResponse(status_code=422, content={'detail': [
            {key: error[key] for key in ('type', 'loc', 'msg')} for error in exc.errors()
        ]})
    return await request_validation_exception_handler(request, exc)

@app.get("/health")
async def health_check():
    return {
        "status": "ok",
    }
