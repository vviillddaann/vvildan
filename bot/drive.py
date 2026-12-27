"""Encrypted copies of the daily dumps on Google Drive."""

import asyncio
import logging
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import httpx

from src.config import Settings

TOKEN_URL = "https://oauth2.googleapis.com/token"
FILES_URL = "https://www.googleapis.com/drive/v3/files"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
FOLDER_NAME = "vvildan-backups"
FOLDER_TYPE = "application/vnd.google-apps.folder"
# Only files with these names are ever deleted from the folder.
BACKUP_NAME = re.compile(r"\d{4}-\d{2}-\d{2}\.dump\.age")


@dataclass(frozen=True)
class DriveConfig:
    client_id: str
    client_secret: str
    refresh_token: str
    age_recipient: str

    @classmethod
    def from_settings(cls, settings: Settings) -> "DriveConfig | None":
        """Return the upload settings, or None if the upload is not fully configured."""
        secret = settings.GOOGLE_CLIENT_SECRET
        token = settings.GOOGLE_REFRESH_TOKEN
        if not (settings.GOOGLE_CLIENT_ID and secret and token and settings.BACKUP_AGE_RECIPIENT):
            logging.warning("Backups are not copied to Google Drive: settings are missing")
            return None
        return cls(
            client_id=settings.GOOGLE_CLIENT_ID,
            client_secret=secret.get_secret_value(),
            refresh_token=token.get_secret_value(),
            age_recipient=settings.BACKUP_AGE_RECIPIENT,
        )


def check(response: httpx.Response) -> httpx.Response:
    """Raise with Google's explanation, which the status code alone doesn't give."""
    if response.is_error:
        raise RuntimeError(f"Google returned {response.status_code}: {response.text[:500]}")
    return response


async def encrypt(source: Path, target: Path, recipient: str) -> None:
    process = await asyncio.create_subprocess_exec(
        "age", "--recipient", recipient, "--output", str(target), str(source)
    )
    try:
        return_code = await process.wait()
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if return_code != 0:
        raise RuntimeError(f"age exited with code {return_code}")


async def get_folder_id(client: httpx.AsyncClient) -> str:
    """Find the backup folder, creating it on the first upload."""
    query = f"name = '{FOLDER_NAME}' and mimeType = '{FOLDER_TYPE}' and trashed = false"
    response = check(await client.get(FILES_URL, params={"q": query, "fields": "files(id)"}))
    if folders := response.json()["files"]:
        return folders[0]["id"]
    response = check(
        await client.post(FILES_URL, json={"name": FOLDER_NAME, "mimeType": FOLDER_TYPE})
    )
    return response.json()["id"]


async def upload(client: httpx.AsyncClient, file: Path, name: str, folder_id: str) -> None:
    session = check(
        await client.post(
            UPLOAD_URL,
            params={"uploadType": "resumable"},
            json={"name": name, "parents": [folder_id]},
        )
    )
    check(await client.put(session.headers["Location"], content=file.read_bytes()))


async def sync_to_drive(
    config: DriveConfig,
    backup_dir: Path,
    keep: int,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[str]:
    """Leave the newest `keep` dumps on Drive, uploading the missing ones.

    Return the names of the uploaded files.
    """
    local = {f"{file.name}.age": file for file in backup_dir.glob("????-??-??.dump")}
    if not local:
        return []

    async with httpx.AsyncClient(timeout=120, transport=transport) as client:
        response = check(
            await client.post(
                TOKEN_URL,
                data={
                    "client_id": config.client_id,
                    "client_secret": config.client_secret,
                    "refresh_token": config.refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        )
        client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"

        folder_id = await get_folder_id(client)
        response = check(
            await client.get(
                FILES_URL,
                params={
                    "q": f"'{folder_id}' in parents and trashed = false",
                    "fields": "files(id,name)",
                    # Of two files with one name, the newer upload is the one kept.
                    "orderBy": "createdTime desc",
                    "pageSize": 1000,
                },
            )
        )
        remote = [f for f in response.json()["files"] if BACKUP_NAME.fullmatch(f["name"])]
        remote_names = {f["name"] for f in remote}
        newest = set(sorted(remote_names | local.keys(), reverse=True)[:keep])

        uploaded = sorted(newest - remote_names)
        with tempfile.TemporaryDirectory() as directory:
            for name in uploaded:
                encrypted = Path(directory) / name
                await encrypt(local[name], encrypted, config.age_recipient)
                await upload(client, encrypted, name, folder_id)

        # Delete only after the uploads succeeded. Deleting skips the trash, which uses quota.
        kept: set[str] = set()
        for old in remote:
            # Drive allows several files with one name, so only one of each is kept.
            if old["name"] in newest - kept:
                kept.add(old["name"])
            else:
                check(await client.delete(f"{FILES_URL}/{old['id']}"))

    return uploaded
