import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.user import User, UserSession
from app.schemas.auth import AuthResponse, LocalLoginRequest, LoginRequest
from app.security.config import auth_settings
from app.security.dependencies import current_user, token_digest, validate_origin
from app.security.passwords import verify_password
from app.security.rate_limit import check_login, clear_failures, record_failure

router = APIRouter(prefix='/auth', tags=['Authentication'])


async def local_user(db: AsyncSession) -> User | None:
    if not auth_settings.local_login_enabled or not auth_settings.local_login_username:
        return None
    return await db.scalar(select(User).where(User.username == auth_settings.local_login_username, User.is_active.is_(True)))


@router.get('/options')
async def options(db: AsyncSession = Depends(get_db)):
    if auth_settings.local_login_enabled and not auth_settings.local_login_username:
        users = (await db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.username))).all()
    else:
        user = await local_user(db)
        users = [user] if user else []
    return {
        'local_login_available': bool(users),
        'display_name': (users[0].full_name or users[0].username) if len(users) == 1 else None,
        'accounts': [{'id': user.id, 'username': user.username,
                      'full_name': user.full_name, 'role': user.role} for user in users],
    }


async def establish_session(user: User, response: Response, db: AsyncSession) -> AuthResponse:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    db.add(UserSession(user_id=user.id, token_digest=token_digest(token), csrf_token=csrf, expires_at=datetime.now(timezone.utc) + timedelta(hours=auth_settings.session_hours)))
    await db.commit()
    response.set_cookie(auth_settings.cookie_name, token, max_age=auth_settings.session_hours * 3600, httponly=True, secure=auth_settings.cookie_secure, samesite='lax', path='/')
    return AuthResponse(user=user, csrf_token=csrf)


@router.post('/local-login', response_model=AuthResponse)
async def local_login(request: Request, response: Response, data: LocalLoginRequest | None = None,
                      db: AsyncSession = Depends(get_db)):
    validate_origin(request, required=True)
    if auth_settings.local_login_enabled and not auth_settings.local_login_username:
        if data is None or data.user_id is None:
            raise HTTPException(status_code=422, detail='Select an account')
        user = await db.scalar(select(User).where(User.id == data.user_id, User.is_active.is_(True)))
    else:
        user = await local_user(db)
    if user is None:
        raise HTTPException(status_code=404, detail='Local login unavailable')
    return await establish_session(user, response, db)


@router.post('/login', response_model=AuthResponse)
async def login(data: LoginRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    validate_origin(request, required=True)
    address = request.client.host if request.client else 'unknown'
    if not check_login(data.username, address):
        raise HTTPException(status_code=429, detail='Too many login attempts')
    user = await db.scalar(select(User).where(User.username == data.username))
    if user is None or not user.is_active or not verify_password(data.password, user.password_hash):
        record_failure(data.username, address)
        raise HTTPException(status_code=401, detail='Invalid credentials')
    clear_failures(data.username, address)
    return await establish_session(user, response, db)


@router.get('/me', response_model=AuthResponse)
async def me(request: Request, user: User = Depends(current_user)):
    return AuthResponse(user=user, csrf_token=request.state.auth_session.csrf_token)


@router.post('/logout', status_code=204)
async def logout(request: Request, response: Response, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    await db.delete(request.state.auth_session)
    await db.commit()
    response.delete_cookie(auth_settings.cookie_name, path='/', secure=auth_settings.cookie_secure, httponly=True, samesite='lax')

