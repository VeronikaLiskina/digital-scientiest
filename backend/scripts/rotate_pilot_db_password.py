"""Rotate the local pilot's default PostgreSQL secret without printing it."""
import asyncio
import os
from pathlib import Path
import secrets

import asyncpg
from dotenv import dotenv_values
from sqlalchemy.engine import make_url


async def main():
    env_file = Path(__file__).resolve().parents[2] / ".env"
    values = dotenv_values(env_file)
    current_url = make_url(values["DATABASE_URL"])
    if current_url.username != "postgres":
        raise SystemExit("This helper is limited to the known local postgres role")
    host_url = current_url.set(drivername="postgresql", host="127.0.0.1", port=55432)
    connection = await asyncpg.connect(host_url.render_as_string(hide_password=False))
    password = secrets.token_urlsafe(36)
    replacements = {
        "POSTGRES_PASSWORD": password,
        "DATABASE_URL": current_url.set(password=password).render_as_string(hide_password=False),
    }
    original = env_file.read_text(encoding="utf-8-sig")
    lines = [line for line in original.splitlines() if line.split("=", 1)[0] not in replacements]
    updated = "\n".join(lines) + "\n" + "\n".join(f"{key}={value}" for key, value in replacements.items()) + "\n"
    temporary = env_file.with_name(".env.pilot-new")
    try:
        temporary.write_text(updated, encoding="utf-8")
        temporary.chmod(0o600)
        # token_urlsafe contains no SQL quotes; never log this statement.
        await connection.execute("ALTER ROLE postgres PASSWORD '" + password + "'")
        try:
            os.replace(temporary, env_file)
        except OSError:
            old = current_url.password.replace("'", "''")
            await connection.execute("ALTER ROLE postgres PASSWORD '" + old + "'")
            raise
    finally:
        await connection.close()
        temporary.unlink(missing_ok=True)
    print("Private database password rotated; .env updated. Restart Compose services.")


if __name__ == "__main__":
    asyncio.run(main())
