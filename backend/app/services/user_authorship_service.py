"""Account identity transitions, independent of publication ownership and roles."""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.author import Author
from app.models.authorship_claim import AuthorshipClaim
from app.models.user import User
from app.schemas.author import AuthorRead
from app.schemas.user import AccountRead, ClaimRead


async def lock_lifecycle(db: AsyncSession, actor: User, *, curator: bool = False):
    # One short transaction lock orders link, claim and activation changes across
    # users. DB uniqueness remains the final guard against other writers.
    await db.execute(text("SELECT pg_advisory_xact_lock(738294061)"))
    # Authentication may have happened before this transaction waited. Recheck
    # access under the same lock that serializes role/deactivation changes.
    await db.refresh(actor)
    if not actor.is_active or (curator and actor.role != "curator"):
        raise HTTPException(403, "Права доступа изменились. Обновите страницу.")


async def locked_user(db: AsyncSession, user_id: int) -> User:
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
    if user is None:
        raise HTTPException(404, "Пользователь не найден")
    return user


async def require_free_author(db: AsyncSession, author_id: int, user_id: int | None = None) -> Author:
    author = await db.get(Author, author_id)
    if author is None:
        raise HTTPException(404, "Автор не найден в справочнике")
    owner = await db.scalar(select(User.id).where(User.author_id == author_id))
    if owner is not None and owner != user_id:
        raise HTTPException(409, "Этот автор уже связан с другой учётной записью")
    return author


async def cancel_pending(db: AsyncSession, user_id: int, reviewer_id: int | None = None):
    await db.execute(update(AuthorshipClaim).where(AuthorshipClaim.user_id == user_id, AuthorshipClaim.status == "pending").values(
        status="cancelled", reviewed_at=datetime.now(timezone.utc), reviewer_id=reviewer_id))


async def commit_identity(db: AsyncSession):
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Данные изменились или автор уже занят. Обновите страницу.") from None


async def account_read(db: AsyncSession, user: User) -> AccountRead:
    claim = await db.scalar(select(AuthorshipClaim).where(AuthorshipClaim.user_id == user.id).order_by(AuthorshipClaim.id.desc()).limit(1))
    author = await db.get(Author, user.author_id) if user.author_id else None
    status = "not_author"
    if author:
        status = "confirmed"
    elif user.is_author:
        status = claim.status if claim and claim.status in ("pending", "rejected") else "unlinked"
    return AccountRead(
        id=user.id, username=user.username, full_name=user.full_name, position=user.position,
        laboratory_id=user.laboratory_id, role=user.role, is_active=user.is_active,
        is_author=user.is_author, author=AuthorRead.model_validate(author) if author else None,
        authorship_status=status, claim=ClaimRead.model_validate(claim) if claim else None,
    )


async def assign_author(db: AsyncSession, user: User, author_id: int | None, reviewer_id: int):
    author = await require_free_author(db, author_id, user.id) if author_id is not None else None
    await cancel_pending(db, user.id, reviewer_id)
    changed = user.author_id != author_id
    user.author_id = author_id
    if author is not None and changed:
        db.add(AuthorshipClaim(user_id=user.id, author_id=author.id, author_name=author.full_name,
            status="approved", reviewer_id=reviewer_id, reviewed_at=datetime.now(timezone.utc)))
