"""The text of an alert: where an error happened, without anything that could come from a user.

Log arguments and exception messages can hold users' data, so they are left out.
"""

import logging
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROJECT_PATHS = (f"{ROOT}/src/", f"{ROOT}/bot/", f"{ROOT}/scripts/")
FRAMES_SHOWN = 8
LAST_FRAMES = 3


def _short_path(path: str) -> str:
    library = path.partition("site-packages/")[2]
    return library or path.removeprefix(f"{ROOT}/")


def _inner(error: BaseException) -> BaseException | None:
    """The exception that led to this one."""
    grouped = getattr(error, "exceptions", None)  # an ExceptionGroup
    if grouped:
        return grouped[0]
    context = None if error.__suppress_context__ else error.__context__
    return error.__cause__ or context


def _names(error: BaseException) -> str:
    """The types of the exception and of those that led to it."""
    chain: list[BaseException] = []
    cause: BaseException | None = error
    while cause is not None and cause not in chain:
        chain.append(cause)
        cause = _inner(cause)
    return " <- ".join(type(link).__qualname__ for link in chain)


def _frames(error: BaseException) -> list[str]:
    """Our own frames of the traceback, and the last ones, where it was raised."""
    frames = traceback.extract_tb(error.__traceback__)
    last = len(frames) - LAST_FRAMES
    shown = [
        f"  {_short_path(frame.filename)}:{frame.lineno} {frame.name}"
        for index, frame in enumerate(frames)
        if index >= last or frame.filename.startswith(PROJECT_PATHS)
    ]
    return shown[-FRAMES_SHOWN:]


def describe(record: logging.LogRecord) -> str:
    """The alert for one ERROR record. The same error gives the same text."""
    path = _short_path(record.pathname)
    lines = [
        f"{record.levelname} in {record.name}",
        f"{path}:{record.lineno} {record.funcName}",
    ]
    # A message with arguments is a template, and ours are all constant text (ruff G001-G004).
    # A library's message without arguments may have been built from data.
    constant = record.args or record.pathname.startswith(PROJECT_PATHS)
    if constant and isinstance(record.msg, str):
        lines.append(record.msg)
    error = record.exc_info[1] if record.exc_info else None
    if error is not None:
        lines.append(_names(error))
        lines.extend(_frames(error))
    return "\n".join(lines)
