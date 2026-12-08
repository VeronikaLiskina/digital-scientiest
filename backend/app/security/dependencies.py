import hashlib
import hmac
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.user import User, UserSession
from app.security.config import auth_settings


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def validate_origin(request: Request, required: bool = False) -> None:
    origin = request.headers.get('origin')
    if (required and not origin) or (origin and origin not in auth_settings.origins):
        raise HTTPException(status_code=403, detail='Origin not allowed')


async def current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    token = request.cookies.get(auth_settings.cookie_name)
    if not token or len(token) > 256:
        raise HTTPException(status_code=401, detail='Authentication required')
    result = await db.execute(select(User, UserSession).join(UserSession, UserSession.user_id == User.id).where(UserSession.token_digest == token_digest(token), UserSession.expires_at > datetime.now(timezone.utc), User.is_active.is_(True)))
    row = result.first()
    if row is None:
        raise HTTPException(status_code=401, detail='Authentication required')
    user, session = row
    request.state.auth_session = session
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        validate_origin(request)
        supplied = request.headers.get('X-CSRF-Token', '')
        if not hmac.compare_digest(supplied.encode('utf-8'), session.csrf_token.encode('ascii')):
            raise HTTPException(status_code=403, detail='Invalid CSRF token')
    return user


def require_curator(user: User = Depends(current_user)) -> User:
    if user.role != 'curator':
        raise HTTPException(status_code=403, detail='Curator access required')
    return user


def enforce_api_access(request: Request, user: User = Depends(current_user)) -> User:
    path = request.url.path.rstrip('/')
    # Auth endpoints are mounted outside the protected API router.
    chat = path == '/assistant/ask' or path == '/assistant/chats' or path.startswith('/assistant/chats/')
    own_identity = ((path == '/api/profile/authorship' and request.method == 'PATCH')
                    or (path == '/api/profile/authorship-claims' and request.method == 'POST'))
    sensitive = (path.startswith('/api/processing-logs') or path.startswith('/api/settings')
                 or path == '/api/ai-settings' or path.startswith('/api/ai-settings/'))
    if (sensitive or (request.method not in ('GET', 'HEAD', 'OPTIONS') and not chat and not own_identity)) and user.role != 'curator':
        raise HTTPException(status_code=403, detail='Curator access required')
    return user

