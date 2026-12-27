import asyncio

from fastapi import HTTPException, UploadFile, status

from src.support import schemas, signatures


def _check_uploads(uploads: list[UploadFile]) -> None:
    if len(uploads) > schemas.MAX_ATTACHMENTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Too many files")
    total = sum(upload.size or 0 for upload in uploads)
    if total > schemas.MAX_ATTACHMENTS_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The files are too large")


async def _read_upload(number: int, upload: UploadFile) -> schemas.Attachment:
    file_bytes = await upload.read()
    if not file_bytes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A file is empty")
    file_type = signatures.detect(file_bytes)
    if file_type is None:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "Only photos and videos can be attached",
        )
    content_type, suffix = file_type
    kind = "video" if content_type.startswith("video/") else "photo"
    # The sender's file name is dropped, so that it cannot mislead whoever opens the file.
    return schemas.Attachment(f"{kind}-{number}.{suffix}", content_type, file_bytes)


async def read_attachments(uploads: list[UploadFile]) -> list[schemas.Attachment]:
    """Check the uploaded files and read them, as they are closed with the request."""
    _check_uploads(uploads)
    numbers = range(1, len(uploads) + 1)
    return await asyncio.gather(*map(_read_upload, numbers, uploads))
