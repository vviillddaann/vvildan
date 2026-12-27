"""Recognise photos and videos by how their bytes begin, whatever the request calls them."""

PREFIXES = (
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"GIF87a", "image/gif", "gif"),
    (b"GIF89a", "image/gif", "gif"),
)
# WebM and MKV begin alike, and only WebM names itself near the start.
MATROSKA_PREFIX = b"\x1a\x45\xdf\xa3"
# RIFF files name their format after their length.
RIFF_FORMATS = (
    (b"WEBP", "image/webp", "webp"),
    (b"AVI ", "video/x-msvideo", "avi"),
)
# MP4 and its relatives name a brand after `ftyp`. These are not ordinary MP4 videos.
BRANDS = (
    (b"heic", "image/heic", "heic"),
    (b"heix", "image/heic", "heic"),
    (b"heif", "image/heif", "heif"),
    (b"mif1", "image/heif", "heif"),
    (b"msf1", "image/heif", "heif"),
    (b"avif", "image/avif", "avif"),
    (b"avis", "image/avif", "avif"),
    (b"qt  ", "video/quicktime", "mov"),
)
AUDIO_BRANDS = (b"M4A ", b"M4B ")
# Older QuickTime videos have no `ftyp` and open with one of these instead.
QUICKTIME_ATOMS = (b"moov", b"wide", b"mdat")
# Where the brand or the RIFF format sits, and how far to look for the name WebM.
NAME_SLICE = slice(8, 12)  # noqa: WPS432
MATROSKA_HEADER = slice(64)  # noqa: WPS432

FileType = tuple[str, str]


def _named(table: tuple, name: bytes) -> FileType | None:
    for known_name, content_type, suffix in table:
        if known_name == name:
            return content_type, suffix
    return None


def _brand_type(brand: bytes) -> FileType | None:
    if brand in AUDIO_BRANDS:
        return None
    return _named(BRANDS, brand) or ("video/mp4", "mp4")


def _matroska_type(start: bytes) -> FileType:
    if b"webm" in start:
        return "video/webm", "webm"
    return "video/x-matroska", "mkv"


def _box_type(file_bytes: bytes) -> FileType | None:
    """MP4, QuickTime and HEIC files are made of boxes, each with its name after its length."""
    if file_bytes[4:8] == b"ftyp":
        return _brand_type(file_bytes[NAME_SLICE])
    if file_bytes[4:8] in QUICKTIME_ATOMS:
        return "video/quicktime", "mov"
    return None


def detect(file_bytes: bytes) -> FileType | None:
    """Return the content type and file suffix, or None for anything else."""
    for prefix, content_type, suffix in PREFIXES:
        if file_bytes.startswith(prefix):
            return content_type, suffix
    if file_bytes.startswith(MATROSKA_PREFIX):
        return _matroska_type(file_bytes[MATROSKA_HEADER])
    if file_bytes.startswith(b"RIFF"):
        return _named(RIFF_FORMATS, file_bytes[NAME_SLICE])
    return _box_type(file_bytes)
