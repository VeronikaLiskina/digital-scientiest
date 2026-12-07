"""Run after `alembic upgrade head`: python -m app.scripts.import_laboratory_roster."""

import asyncio
import json

from app.db.database import async_session_maker
from app.services.laboratory_roster import import_laboratory_roster


async def main() -> None:
    async with async_session_maker() as db:
        result = await import_laboratory_roster(db)
        await db.commit()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
