from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.author import Author
from app.models.laboratory import Laboratory
from app.schemas.laboratory import LaboratoryCreate, LaboratoryRead, LaboratoryUpdate


router = APIRouter(prefix="/laboratories", tags=["Laboratories"])


async def _get_laboratory(db: AsyncSession, laboratory_id: int) -> Laboratory:
    lab = await db.get(Laboratory, laboratory_id)
    if lab is None:
        raise HTTPException(status_code=404, detail="Лаборатория не найдена")
    return lab


async def _validate_name(db: AsyncSession, name: str, laboratory_id: int | None = None) -> str:
    name = " ".join(name.split())
    query = select(Laboratory.id).where(func.lower(Laboratory.name) == name.lower())
    if laboratory_id is not None:
        query = query.where(Laboratory.id != laboratory_id)
    if (await db.scalar(query)) is not None:
        raise HTTPException(status_code=409, detail="Лаборатория с таким названием уже существует")
    return name


async def _get_authors(db: AsyncSession, author_ids: list[int]) -> list[Author]:
    ids = set(author_ids)
    authors = list((await db.scalars(select(Author).where(Author.id.in_(ids)).order_by(Author.full_name))).all())
    if len(authors) != len(ids):
        raise HTTPException(status_code=400, detail="Один из выбранных авторов не найден")
    return authors


async def _save(db: AsyncSession, lab: Laboratory) -> Laboratory:
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Название лаборатории уже занято или список авторов изменился") from None
    await db.refresh(lab)
    return lab


@router.post("", response_model=LaboratoryRead, status_code=status.HTTP_201_CREATED)
async def create_laboratory(data: LaboratoryCreate, db: AsyncSession = Depends(get_db)):
    name = await _validate_name(db, data.name)
    authors = await _get_authors(db, data.author_ids)
    lab = Laboratory(name=name, authors=authors)
    db.add(lab)
    return await _save(db, lab)


@router.get("", response_model=list[LaboratoryRead])
async def get_laboratories(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Laboratory).order_by(Laboratory.name))
    return result.scalars().all()


@router.get("/{laboratory_id}", response_model=LaboratoryRead)
async def get_laboratory(laboratory_id: int, db: AsyncSession = Depends(get_db)):
    return await _get_laboratory(db, laboratory_id)


@router.patch("/{laboratory_id}", response_model=LaboratoryRead)
async def update_laboratory(laboratory_id: int, data: LaboratoryUpdate, db: AsyncSession = Depends(get_db)):
    lab = await _get_laboratory(db, laboratory_id)
    name = await _validate_name(db, data.name, laboratory_id) if data.name is not None else lab.name
    authors = await _get_authors(db, data.author_ids) if data.author_ids is not None else None
    lab.name = name
    if authors is not None:
        lab.authors = authors
    return await _save(db, lab)


@router.delete("/{laboratory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_laboratory(laboratory_id: int, db: AsyncSession = Depends(get_db)):
    lab = await _get_laboratory(db, laboratory_id)
    await db.delete(lab)
    await db.commit()
