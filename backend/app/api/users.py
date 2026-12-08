from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.authorship_claim import AuthorshipClaim
from app.models.user import User, UserSession
from app.schemas.user import AccountRead, ClaimQueueRead, ClaimRead, ClaimReview, UserCreate, UserUpdate
from app.security.dependencies import require_curator
from app.security.passwords import hash_password
from app.services.user_authorship_service import (
    account_read, assign_author, commit_identity, locked_user, lock_lifecycle, require_free_author,
)


router = APIRouter(prefix="/users", tags=["Users"], dependencies=[Depends(require_curator)])


@router.get("", response_model=list[AccountRead])
async def list_users(db: AsyncSession = Depends(get_db)):
    users = (await db.scalars(select(User).order_by(User.id.desc()))).all()
    return [await account_read(db, user) for user in users]


@router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
async def create_user(data: UserCreate, db: AsyncSession = Depends(get_db), admin: User = Depends(require_curator)):
    await lock_lifecycle(db, admin, curator=True)
    if await db.scalar(select(User.id).where(User.username == data.username)):
        raise HTTPException(409, "Пользователь с таким логином уже существует")
    if data.author_id is not None:
        await require_free_author(db, data.author_id)
    user = User(username=data.username, full_name=data.full_name or None,
                password_hash=hash_password(data.password.get_secret_value()),
                role=data.role, is_active=True, is_author=data.is_author)
    db.add(user)
    await db.flush()
    await assign_author(db, user, data.author_id, admin.id)
    await commit_identity(db)
    return await account_read(db, user)


@router.get("/authorship-claims", response_model=list[ClaimQueueRead])
async def list_claims(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(AuthorshipClaim, User).join(User, User.id == AuthorshipClaim.user_id)
        .where(AuthorshipClaim.status == "pending").order_by(AuthorshipClaim.id))).all()
    return [ClaimQueueRead(**ClaimRead.model_validate(claim).model_dump(), username=user.username,
        full_name=user.full_name, user_active=user.is_active) for claim, user in rows]


@router.post("/authorship-claims/{claim_id}/review", response_model=ClaimRead)
async def review_claim(claim_id: int, data: ClaimReview, db: AsyncSession = Depends(get_db), admin: User = Depends(require_curator)):
    await lock_lifecycle(db, admin, curator=True)
    claim = await db.scalar(select(AuthorshipClaim).where(AuthorshipClaim.id == claim_id).with_for_update())
    if claim is None:
        raise HTTPException(404, "Заявка не найдена")
    if claim.status != "pending":
        raise HTTPException(409, "Заявка уже рассмотрена или отменена")
    user = await locked_user(db, claim.user_id)
    if data.decision == "approved":
        if not user.is_active or not user.is_author or user.author_id is not None:
            raise HTTPException(409, "Состояние учётной записи изменилось; подтвердить заявку нельзя")
        if claim.author_id is None:
            raise HTTPException(409, "Автор удалён из справочника; отклоните заявку")
        await require_free_author(db, claim.author_id, user.id)
        user.author_id = claim.author_id
    claim.status = data.decision
    claim.reason = data.reason if data.decision == "rejected" else None
    claim.reviewer_id = admin.id
    claim.reviewed_at = datetime.now(timezone.utc)
    await commit_identity(db)
    return claim


@router.patch("/{user_id}", response_model=AccountRead)
async def update_user(user_id: int, data: UserUpdate, db: AsyncSession = Depends(get_db), admin: User = Depends(require_curator)):
    await lock_lifecycle(db, admin, curator=True)
    user = await locked_user(db, user_id)
    if user.id == admin.id and (data.role == "researcher" or data.is_active is False):
        raise HTTPException(409, "Нельзя отключить свою учётную запись или понизить свою роль")
    if data.role is not None:
        user.role = data.role
    if data.is_active is not None:
        user.is_active = data.is_active
        if not data.is_active:
            await db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    if {"is_author", "author_id"} & data.model_fields_set:
        intent = data.is_author if data.is_author is not None else user.is_author
        target = data.author_id if "author_id" in data.model_fields_set else user.author_id
        if not intent:
            if "author_id" in data.model_fields_set and data.author_id is not None:
                raise HTTPException(422, "Выберите авторство перед привязкой автора")
            target = None
        await assign_author(db, user, target, admin.id)
        user.is_author = intent
    await commit_identity(db)
    return await account_read(db, user)
