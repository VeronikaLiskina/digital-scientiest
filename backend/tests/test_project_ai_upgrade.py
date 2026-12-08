import pytest
from sqlalchemy import select

from app.models.user import User
from app.services.ai_configuration import (
    AIConfiguration, ai_account_scope, get_ai_configuration, get_project_ai_configuration,
    save_ai_configuration, save_project_ai_configuration,
)

pytestmark = pytest.mark.asyncio


async def add_account(db, username, role='curator'):
    user=User(username=username,role=role,password_hash='not-used-in-this-migration')
    db.add(user); await db.commit(); return user.id


async def test_migration_promotes_existing_admin_connection_and_new_users_inherit():
    from app.scripts.migrate_project_ai import migrate_project_ai
    from conftest import TestingSessionLocal
    async with TestingSessionLocal() as db:
        admin_id=await add_account(db,'old-admin')
        researcher_id=await add_account(db,'new-scientist','researcher')
        with ai_account_scope(admin_id):
            save_ai_configuration(AIConfiguration(api_key='existing-key',model='existing-model',enabled=True))
        assert await migrate_project_ai(db,from_user_id=admin_id)
        assert get_project_ai_configuration().model=='existing-model'
        with ai_account_scope(researcher_id):
            assert get_ai_configuration().api_key=='existing-key'


async def test_automatic_migration_preserves_existing_project_connection():
    from app.scripts.migrate_project_ai import migrate_project_ai
    from conftest import TestingSessionLocal
    save_project_ai_configuration(AIConfiguration(api_key='project-key',model='project-model',enabled=True))
    async with TestingSessionLocal() as db:
        admin_id=await add_account(db,'old-admin')
        with ai_account_scope(admin_id):
            save_ai_configuration(AIConfiguration(api_key='personal-key',model='personal-model',enabled=True))
        assert not await migrate_project_ai(db)
        assert get_project_ai_configuration().api_key=='project-key'


async def test_migration_never_promotes_a_researchers_private_connection():
    from app.scripts.migrate_project_ai import migrate_project_ai
    from conftest import TestingSessionLocal
    async with TestingSessionLocal() as db:
        user_id=await add_account(db,'scientist','researcher')
        with ai_account_scope(user_id):
            save_ai_configuration(AIConfiguration(api_key='private-key',enabled=True))
        with pytest.raises(ValueError,match='active administrator'):
            await migrate_project_ai(db,from_user_id=user_id)
