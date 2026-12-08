from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.publications import publication_load_options
from app.db.database import get_db
from app.models.author import Author
from app.models.authorship_claim import AuthorshipClaim
from app.models.publication import Publication
from app.models.user import User
from app.schemas.publication import PublicationRead
from app.schemas.user import AccountRead, AuthorshipUpdate, ClaimCreate, ClaimRead
from app.security.dependencies import current_user
from app.services.user_authorship_service import account_read, cancel_pending, commit_identity, locked_user, lock_lifecycle

router = APIRouter(prefix="/profile", tags=["Profile"])


@router.get("", response_model=AccountRead)
async def get_profile(db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    return await account_read(db, user)


@router.patch("/authorship", response_model=AccountRead)
async def update_authorship(data: AuthorshipUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    await lock_lifecycle(db, user)
    user = await locked_user(db, user.id)
    pending = await db.scalar(select(AuthorshipClaim.id).where(AuthorshipClaim.user_id == user.id, AuthorshipClaim.status == "pending"))
    if not data.is_author:
        if (user.author_id is not None or pending is not None) and not data.confirm_unlink:
            raise HTTPException(409, "Подтвердите отвязку автора или отмену заявки")
        user.author_id = None
        await cancel_pending(db, user.id)
    user.is_author = data.is_author
    await commit_identity(db)
    return await account_read(db, user)


@router.post("/authorship-claims", response_model=ClaimRead, status_code=status.HTTP_201_CREATED)
async def submit_claim(data: ClaimCreate, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    await lock_lifecycle(db, user)
    user = await locked_user(db, user.id)
    if user.author_id is not None:
        raise HTTPException(409, "Сначала отвяжите текущего автора")
    if await db.scalar(select(AuthorshipClaim.id).where(AuthorshipClaim.user_id == user.id, AuthorshipClaim.status == "pending")):
        raise HTTPException(409, "Заявка уже ожидает рассмотрения")
    author = await db.get(Author, data.author_id)
    if author is None:
        raise HTTPException(404, "Автор не найден в справочнике. Обратитесь к администратору.")
    user.is_author = True
    claim = AuthorshipClaim(user_id=user.id, author_id=author.id, author_name=author.full_name)
    db.add(claim)
    await commit_identity(db)
    return claim


@router.get("/publications", response_model=list[PublicationRead])
async def own_publications(db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    if user.author_id is None:
        raise HTTPException(403, "Для этого раздела требуется подтверждённая связь с автором")
    result = await db.scalars(select(Publication).where(Publication.authors.any(Author.id == user.author_id))
        .options(*publication_load_options()).order_by(Publication.id.desc()))
    return list(result.all())
