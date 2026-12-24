"""Daily PostgreSQL backup, run by the bot as a background task."""

import asyncio
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.engine import make_url

from bot.drive import DriveConfig, sync_to_drive
from src.config import Settings

BACKUP_DIR = Path(__file__).resolve().parent.parent / "backups" / "daily"
KEEP = 5
CHECK_INTERVAL_SECONDS = 60 * 60


def pg_environment(database_url: str) -> dict[str, str]:
    """Return the PG* variables pg_dump needs to reach the application's database."""
    url = make_url(database_url)
    values = {
        "PGHOST": url.host,
        "PGPORT": str(url.port) if url.port else None,
        "PGUSER": url.username,
        "PGPASSWORD": url.password,
        "PGDATABASE": url.database,
    }
    return {name: value for name, value in values.items() if value}


async def create_backup(database_url: str, backup_dir: Path = BACKUP_DIR) -> Path | None:
    """Dump the database unless today's (UTC) copy exists, keeping the newest copies."""
    file = backup_dir / f"{datetime.now(timezone.utc):%Y-%m-%d}.dump"
    # One copy per day, so restarts and deploys don't push older days out.
    if file.exists():
        return None

    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = file.with_name(f"{file.name}.tmp")
    partial.unlink(missing_ok=True)
    # Create the file first, so the dump is never readable by other users.
    partial.touch(mode=0o600)
    try:
        process = await asyncio.create_subprocess_exec(
            "pg_dump",
            "--format=custom",
            f"--file={partial}",
            env={**os.environ, **pg_environment(database_url)},
        )
        try:
            return_code = await process.wait()
        finally:
            # Don't leave pg_dump running when the bot stops.
            if process.returncode is None:
                process.kill()
                await process.wait()
        if return_code != 0:
            raise RuntimeError(f"pg_dump exited with code {return_code}")
        partial.replace(file)
    finally:
        partial.unlink(missing_ok=True)

    for old in sorted(backup_dir.glob("????-??-??.dump"), reverse=True)[KEEP:]:
        old.unlink()
    return file


async def run_daily_backups(settings: Settings) -> None:
    if settings.MODE == "DEV":
        logging.info("Backups are off in DEV mode")
        return

    drive = DriveConfig.from_settings(settings)
    # Checking hourly, not every 24 hours, retries a failed backup the same day.
    while True:
        try:
            file = await create_backup(settings.DATABASE_URL)
            if file:
                logging.info("Backup saved: %s", file)
        except Exception:
            logging.exception("Backup failed, retrying later")
        if drive:
            try:
                for name in await sync_to_drive(drive, BACKUP_DIR, keep=KEEP):
                    logging.info("Backup copied to Google Drive: %s", name)
            except Exception:
                logging.exception("Google Drive upload failed, retrying later")
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)
