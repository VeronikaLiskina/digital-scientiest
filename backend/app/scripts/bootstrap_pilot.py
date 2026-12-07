"""Provision the explicitly approved first local curator; never print passwords."""
import argparse
import asyncio
import secrets
from pathlib import Path
from sqlalchemy import select
from app.db.database import async_session_maker
from app.models.user import User
from app.models.laboratory import Laboratory
from app.security.passwords import hash_password


async def provision(credentials_file: Path):
    async with async_session_maker() as db:
        existing = await db.scalar(select(User).where(User.username == "veronika"))
        if existing:
            print("Local curator already exists; credentials were not changed.")
            return
        lab = await db.scalar(select(Laboratory).where(Laboratory.name.ilike("%комплексных исследований Арктики%")))
        if not lab:
            raise SystemExit("The approved Arctic laboratory must exist before provisioning.")
        password = secrets.token_urlsafe(24)
        db.add(User(username="veronika", role="curator", password_hash=hash_password(password),
                    full_name="Лискина Вероника Ивановна", position="лаборант", laboratory_id=lab.id))
        # Exclusive file creation avoids overwriting a user's existing credentials.
        with credentials_file.open("x", encoding="utf-8") as target:
            target.write("Локальная учётная запись: veronika\nФИО: Лискина Вероника Ивановна\n"
                         "Должность: лаборант\nЛаборатория комплексных исследований Арктики\n"
                         "В текущем локальном режиме пароль вводить не нужно.\n"
                         f"Резервный пароль для обычного входа: {password}\n")
        credentials_file.chmod(0o600)
        await db.commit()
        print("Approved local curator created; reserve password saved locally, not displayed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--credentials-file", type=Path, required=True)
    asyncio.run(provision(parser.parse_args().credentials_file))
