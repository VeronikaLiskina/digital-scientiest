"""Provision the institute's passwordless administrator without an interactive prompt."""
import asyncio
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import async_session_maker
from app.models.user import User
from app.security.passwords import hash_password


async def ensure_institute_admin(db: AsyncSession) -> User:
    user = await db.scalar(select(User).where(User.username == 'izk-admin').with_for_update())
    if user is not None and user.role != 'curator':
        raise ValueError('The username izk-admin already belongs to a non-administrator account.')
    if user is None:
        user = User(username='izk-admin', role='curator',
                    password_hash=hash_password(secrets.token_urlsafe(48)))
        db.add(user)
    user.full_name = 'Администратор ИЗК СО РАН'
    user.is_active = True
    await db.commit()
    await db.refresh(user)
    return user


async def main():
    async with async_session_maker() as db:
        await ensure_institute_admin(db)
    print('Institute administrator ready: izk-admin (passwordless account selection).')


if __name__ == '__main__':
    asyncio.run(main())
