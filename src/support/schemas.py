from dataclasses import dataclass
from typing import Annotated

from fastapi import UploadFile
from pydantic import BaseModel, BeforeValidator, Field

MAX_ATTACHMENTS = 5
MAX_MESSAGE_LENGTH = 2000
# The most a bot can upload to Telegram, used here for all the files together.
MAX_ATTACHMENTS_BYTES = 52_428_800  # 50 MB


def _plain_line_breaks(text: object) -> object:
    """Forms send a line break as two characters, while the text field counts it as one."""
    return text.replace("\r\n", "\n") if isinstance(text, str) else text


class SupportForm(BaseModel):
    """A message to support, as the multipart form sends it."""

    body: Annotated[str, BeforeValidator(_plain_line_breaks)] = Field(
        min_length=1,
        max_length=MAX_MESSAGE_LENGTH,
    )
    files: list[UploadFile] = Field(default_factory=list)


@dataclass(frozen=True)
class Attachment:
    name: str
    content_type: str
    file_bytes: bytes
