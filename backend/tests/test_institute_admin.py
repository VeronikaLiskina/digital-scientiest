import pytest
from sqlalchemy import select

from app.models.user import User
from app.security.passwords import hash_password

pytestmark = pytest.mark.asyncio


async def test_provisioned_institute_admin_is_active_and_idempotent():
    from app.scripts.ensure_institute_admin import ensure_institute_admin
    from conftest import TestingSessionLocal
    async with TestingSessionLocal() as db:
        account = await ensure_institute_admin(db)
        original_id, original_hash = account.id, account.password_hash
        assert account.username == 'izk-admin'
        assert account.full_name == 'Администратор ИЗК СО РАН'
        assert account.role == 'curator' and account.is_active
    async with TestingSessionLocal() as db:
        account = await ensure_institute_admin(db)
        assert account.id == original_id and account.password_hash == original_hash
        assert len((await db.scalars(select(User))).all()) == 1


async def test_existing_institute_admin_keeps_password_and_gets_russian_name():
    from app.scripts.ensure_institute_admin import ensure_institute_admin
    from conftest import TestingSessionLocal
    stored_hash = hash_password('existing institute password')
    async with TestingSessionLocal() as db:
        db.add(User(username='izk-admin', full_name='Administrator IZK SO RAN', role='curator', password_hash=stored_hash))
        await db.commit()
        account = await ensure_institute_admin(db)
        assert account.full_name == 'Администратор ИЗК СО РАН'
        assert account.password_hash == stored_hash


async def test_provisioning_does_not_promote_a_conflicting_researcher():
    from app.scripts.ensure_institute_admin import ensure_institute_admin
    from conftest import TestingSessionLocal
    async with TestingSessionLocal() as db:
        db.add(User(username='izk-admin', role='researcher', password_hash='keep-this'))
        await db.commit()
        with pytest.raises(ValueError, match='already belongs'):
            await ensure_institute_admin(db)
        assert (await db.scalar(select(User).where(User.username == 'izk-admin'))).role == 'researcher'
