import asyncio

from fastapi import HTTPException, UploadFile, status

from src.support import schemas

# Phone and video formats that some browsers send without their type.
UNTYPED_MEDIA_SUFFIXES = (".heic", ".heif", ".mkv")


def _is_media(upload: UploadFile) -> bool:
    content_type = upload.content_type or ""
    if content_type.startswith(("image/", "video/")):
        return True
    name = (upload.filename or "").lower()
    return content_type == "application/octet-stream" and name.endswith(UNTYPED_MEDIA_SUFFIXES)


def _check_uploads(uploads: list[UploadFile]) -> None:
    if len(uploads) > schemas.MAX_ATTACHMENTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Too many files")
    if not all(map(_is_media, uploads)):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Only photos and videos can be attached",
        )
    total = sum(upload.size or 0 for upload in uploads)
    if total > schemas.MAX_ATTACHMENTS_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The files are too large")


async def _read_upload(upload: UploadFile) -> schemas.Attachment:
    file_bytes = await upload.read()
    if not file_bytes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A file is empty")
    return schemas.Attachment(
        upload.filename or "attachment",
        upload.content_type or "",
        file_bytes,
    )


async def read_attachments(uploads: list[UploadFile]) -> list[schemas.Attachment]:
    """Check the uploaded files and read them, as they are closed with the request."""
    _check_uploads(uploads)
    return await asyncio.gather(*map(_read_upload, uploads))
