"""Provision an account interactively: python -m app.scripts.create_user USERNAME ROLE."""
import argparse
import asyncio
import getpass
from sqlalchemy.exc import IntegrityError
from app.db.database import async_session_maker
from app.models.user import User
from app.security.passwords import hash_password


async def create_user(username: str, role: str, password: str, full_name: str | None = None, position: str | None = None, laboratory_id: int | None = None):
    async with async_session_maker() as db:
        db.add(User(username=username, role=role, password_hash=hash_password(password), full_name=full_name, position=position, laboratory_id=laboratory_id))
        try:
            await db.commit()
        except IntegrityError:
            raise SystemExit('Could not create user; username may already exist.')


def main():
    parser = argparse.ArgumentParser(description='Create a local account')
    parser.add_argument('username')
    parser.add_argument('role', choices=['researcher', 'curator'])
    parser.add_argument('--full-name')
    parser.add_argument('--position')
    parser.add_argument('--laboratory-id', type=int)
    args = parser.parse_args()
    if not args.username.strip() or len(args.username) > 255:
        parser.error('username must contain 1 to 255 characters')
    password = getpass.getpass('Password: ')
    if len(password) < 12:
        raise SystemExit('Password must contain at least 12 characters.')
    if password != getpass.getpass('Confirm password: '):
        raise SystemExit('Passwords do not match.')
    asyncio.run(create_user(args.username, args.role, password, args.full_name, args.position, args.laboratory_id))
    print('User created.')


if __name__ == '__main__':
    main()
