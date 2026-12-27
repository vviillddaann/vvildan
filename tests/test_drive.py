import json
import os

import httpx
import pytest

from bot.drive import DriveConfig, sync_to_drive

CONFIG = DriveConfig("client", "secret", "refresh", "age1recipient")


class FakeDrive:
    """Answer the Google requests, keeping the files of the backup folder in memory."""

    def __init__(self, names: tuple[str, ...] = (), fail_uploads: bool = False) -> None:
        # Keyed by id: like Drive, the folder can hold several files with one name.
        self.files = {f"id-{index}": name for index, name in enumerate(names)}
        self.uploaded: dict[str, bytes] = {}
        self.fail_uploads = fail_uploads

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "access"})
        assert request.headers["Authorization"] == "Bearer access"
        if request.method == "GET":
            if "mimeType" in request.url.params["q"]:
                return httpx.Response(200, json={"files": [{"id": "folder"}]})
            files = [{"id": id_, "name": name} for id_, name in self.files.items()]
            return httpx.Response(200, json={"files": files})
        if request.method == "POST":
            name = json.loads(request.content)["name"]
            location = f"https://www.googleapis.com/session/{name}"
            return httpx.Response(200, headers={"Location": location})
        if request.method == "PUT":
            if self.fail_uploads:
                return httpx.Response(500, text="broken")
            name = request.url.path.rsplit("/", 1)[1]
            self.uploaded[name] = request.content
            self.files[f"id-{name}"] = name
            return httpx.Response(200, json={})
        del self.files[request.url.path.rsplit("/", 1)[1]]
        return httpx.Response(204)


@pytest.fixture
def backup_dir(tmp_path, monkeypatch):
    """Dumps of two days, and an `age` on PATH that marks what it "encrypted"."""
    script = tmp_path / "age"
    script.write_text('#!/bin/sh\n{ printf "encrypted:"; cat "$5"; } > "$4"\n')
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")

    directory = tmp_path / "daily"
    directory.mkdir()
    for day in ("06", "07"):
        (directory / f"2000-01-{day}.dump").write_text(f"day {day}")
    return directory


async def sync(drive: FakeDrive, backup_dir) -> list[str]:
    return await sync_to_drive(CONFIG, backup_dir, keep=5, transport=httpx.MockTransport(drive))


@pytest.mark.asyncio
async def test_uploads_encrypted_dumps_and_keeps_five(backup_dir) -> None:
    old = tuple(f"2000-01-0{day}.dump.age" for day in range(1, 6))
    drive = FakeDrive((*old, "notes.txt"))

    assert await sync(drive, backup_dir) == ["2000-01-06.dump.age", "2000-01-07.dump.age"]
    assert drive.uploaded["2000-01-07.dump.age"] == b"encrypted:day 07"
    assert sorted(drive.files.values()) == [
        "2000-01-03.dump.age",
        "2000-01-04.dump.age",
        "2000-01-05.dump.age",
        "2000-01-06.dump.age",
        "2000-01-07.dump.age",
        "notes.txt",
    ]
    assert await sync(drive, backup_dir) == []


@pytest.mark.asyncio
async def test_failed_upload_deletes_nothing(backup_dir) -> None:
    old = tuple(f"2000-01-0{day}.dump.age" for day in range(1, 6))
    drive = FakeDrive(old, fail_uploads=True)

    with pytest.raises(RuntimeError, match="500"):
        await sync(drive, backup_dir)

    assert sorted(drive.files.values()) == list(old)


@pytest.mark.asyncio
async def test_leaves_one_copy_per_date(backup_dir) -> None:
    days = (1, 3, 3, 4, 5, 6, 6, 6, 7)
    drive = FakeDrive(tuple(f"2000-01-0{day}.dump.age" for day in days))

    assert await sync(drive, backup_dir) == []
    assert sorted(drive.files.values()) == [f"2000-01-0{day}.dump.age" for day in range(3, 8)]
