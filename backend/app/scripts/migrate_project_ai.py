"""Preserve a working old administrator connection when upgrading to shared AI."""
import argparse
import asyncio
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.database import async_session_maker
from app.models.user import User
from app.services.ai_configuration import (
    ai_account_scope, get_ai_configuration, save_project_ai_configuration,
)


async def migrate_project_ai(db: AsyncSession, *, from_user_id: int | None = None) -> bool:
    base = Path(settings.ai_config_path)
    if from_user_id is None and base.exists():
        return False
    users = (await db.scalars(select(User).where(User.role == 'curator', User.is_active.is_(True)))).all()
    if from_user_id is not None:
        users = [user for user in users if user.id == from_user_id]
        if not users:
            raise ValueError('The source account must be an active administrator.')
    candidates = []
    for user in users:
        path = base.parent / 'accounts' / f'{user.id}.json'
        if path.is_file():
            with ai_account_scope(user.id):
                config = get_ai_configuration()
            if config.api_key and config.enabled:
                candidates.append((path.stat().st_mtime, user.id, config))
    if not candidates:
        return False
    _, owner_id, config = max(candidates, key=lambda item: (item[0], item[1]))
    with ai_account_scope(owner_id):
        save_project_ai_configuration(config)
    return True


async def main(from_user_id=None):
    async with async_session_maker() as db:
        changed = await migrate_project_ai(db, from_user_id=from_user_id)
    print('Project AI connection migrated.' if changed else 'Project AI connection unchanged.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from-user-id', type=int)
    asyncio.run(main(parser.parse_args().from_user_id))
