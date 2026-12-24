import asyncio
import os
from datetime import datetime, timezone

import pytest

from bot.backup import create_backup, pg_environment, run_daily_backups
from src.config import get_settings

DATABASE_URL = "postgresql+asyncpg://user:secret@db:5432/courier"


@pytest.fixture
def fake_pg_dump(tmp_path, monkeypatch):
    """Put a pg_dump on PATH that writes the database name it was given."""

    def install(exit_code: int = 0) -> None:
        script = tmp_path / "pg_dump"
        script.write_text(
            "#!/bin/sh\n"
            'for arg; do case "$arg" in --file=*) file="${arg#--file=}";; esac; done\n'
            'printf "%s" "$PGDATABASE" > "$file"\n'
            f"exit {exit_code}\n"
        )
        script.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")

    return install


def test_pg_environment_reads_database_url() -> None:
    assert pg_environment(DATABASE_URL) == {
        "PGHOST": "db",
        "PGPORT": "5432",
        "PGUSER": "user",
        "PGPASSWORD": "secret",
        "PGDATABASE": "courier",
    }


@pytest.mark.asyncio
async def test_create_backup_once_a_day_and_keeps_five(tmp_path, fake_pg_dump) -> None:
    fake_pg_dump()
    backup_dir = tmp_path / "daily"
    backup_dir.mkdir()
    for day in range(1, 7):
        (backup_dir / f"2000-01-0{day}.dump").touch()

    file = await create_backup(DATABASE_URL, backup_dir)

    assert file is not None
    assert file.name == f"{datetime.now(timezone.utc):%Y-%m-%d}.dump"
    assert file.read_text() == "courier"
    assert file.stat().st_mode & 0o777 == 0o600
    assert sorted(path.name for path in backup_dir.iterdir()) == [
        "2000-01-03.dump",
        "2000-01-04.dump",
        "2000-01-05.dump",
        "2000-01-06.dump",
        file.name,
    ]
    assert await create_backup(DATABASE_URL, backup_dir) is None


@pytest.mark.asyncio
async def test_create_backup_leaves_no_file_when_pg_dump_fails(tmp_path, fake_pg_dump) -> None:
    fake_pg_dump(exit_code=1)
    backup_dir = tmp_path / "daily"

    with pytest.raises(RuntimeError):
        await create_backup(DATABASE_URL, backup_dir)

    assert list(backup_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_no_backups_in_dev_mode(monkeypatch) -> None:
    async def fail(*args, **kwargs):
        raise AssertionError("A backup was started")

    monkeypatch.setattr("bot.backup.create_backup", fail)
    monkeypatch.setattr("bot.backup.sync_to_drive", fail)
    settings = get_settings().model_copy(update={"MODE": "DEV"})

    # In other modes this loops forever.
    await asyncio.wait_for(run_daily_backups(settings), timeout=1)
