from fastapi import APIRouter, Depends

from app.security.dependencies import enforce_api_access
from app.security.ai_scope import personal_ai_account

from app.api.authors import router as authors_router
from app.api.ai_settings import router as ai_settings_router
from app.api.document_chunks import router as document_chunks_router
from app.api.keywords import router as keywords_router
from app.api.laboratories import router as laboratories_router
from app.api.processing_logs import router as processing_logs_router
from app.api.publication_imports import router as publication_imports_router
from app.api.publications import router as publications_router
from app.api.source_files import router as source_files_router
from app.api.topics import router as topics_router
from app.api.users import router as users_router
from app.api.profile import router as profile_router


api_router = APIRouter(prefix="/api", dependencies=[Depends(enforce_api_access), Depends(personal_ai_account)])

api_router.include_router(authors_router)
api_router.include_router(ai_settings_router)
api_router.include_router(users_router)
api_router.include_router(profile_router)
api_router.include_router(laboratories_router)
api_router.include_router(topics_router)
api_router.include_router(keywords_router)
api_router.include_router(source_files_router)
api_router.include_router(publications_router)
api_router.include_router(publication_imports_router)
api_router.include_router(document_chunks_router)
api_router.include_router(processing_logs_router)
