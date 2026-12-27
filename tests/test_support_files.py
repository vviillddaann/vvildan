import asyncio
from unittest.mock import AsyncMock

import pytest

from src import background
from src.support import service, signatures


@pytest.mark.parametrize(
    ("start", "file_type"),
    [
        (b"\xff\xd8\xff\xe1", ("image/jpeg", "jpg")),
        (b"\x89PNG\r\n\x1a\n", ("image/png", "png")),
        (b"GIF89a", ("image/gif", "gif")),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", ("image/webp", "webp")),
        (b"RIFF\x00\x00\x00\x00AVI LIST", ("video/x-msvideo", "avi")),
        (b"\x00\x00\x00\x18ftypheic", ("image/heic", "heic")),
        (b"\x00\x00\x00\x18ftypmif1", ("image/heif", "heif")),
        (b"\x00\x00\x00\x14ftypqt  ", ("video/quicktime", "mov")),
        (b"\x00\x00\x00\x18ftypisom", ("video/mp4", "mp4")),
        (b"\x1a\x45\xdf\xa3\x9fB\x82\x84webm", ("video/webm", "webm")),
        (b"\x1a\x45\xdf\xa3\x9fB\x82\x88matroska", ("video/x-matroska", "mkv")),
        (b"\x00\x00\x00\x08wide", ("video/quicktime", "mov")),
        (b"\x00\x00\x01\x00moov", ("video/quicktime", "mov")),
        (b"\x00\x00\x00\x18ftypM4A ", None),
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", None),
        (b"MZ\x90\x00", None),
        (b"PK\x03\x04", None),
        (b"<svg xmlns=", None),
    ],
)
def test_file_type_is_read_from_its_bytes(start, file_type) -> None:
    assert signatures.detect(b"".join((start, b"the rest"))) == file_type


@pytest.mark.asyncio
async def test_program_labelled_as_a_photo_is_refused(auth_ac, monkeypatch) -> None:
    deliver = AsyncMock()
    monkeypatch.setattr(service, "deliver_support_message", deliver)

    response = await auth_ac.client.post(
        "/api/support",
        data={"body": "Hi"},
        files=[("files", ("photo.jpg", b"MZ\x90\x00", "image/jpeg"))],
    )

    assert response.status_code == 415
    deliver.assert_not_called()


@pytest.mark.asyncio
async def test_files_are_renamed_after_what_they_are(auth_ac, monkeypatch) -> None:
    deliver = AsyncMock()
    monkeypatch.setattr(service, "deliver_support_message", deliver)
    photo = ("files", ("invoice.exe", b"\xff\xd8\xff", "application/x-msdownload"))
    video = ("files", ("../clip", b"\x00\x00\x00\x18ftypmp42", ""))

    form = {"body": "Hi"}

    response = await auth_ac.client.post("/api/support", data=form, files=[photo, video])

    assert response.status_code == 202
    await asyncio.gather(*background._tasks)
    first, second = deliver.await_args.args[2]
    assert (first.name, first.content_type) == ("photo-1.jpg", "image/jpeg")
    assert (second.name, second.content_type) == ("video-2.mp4", "video/mp4")
