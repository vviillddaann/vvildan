"""The committed dumps are public, so they carry rows of location tables only.

The table of contents is read here: CI has no `pg_restore` new enough for these dumps.
"""

from io import BytesIO
from pathlib import Path

import pytest

BACKUPS = Path(__file__).resolve().parent.parent / "backups"
LOCATION_TABLES = frozenset(
    (
        "airport_names",
        "airports",
        "alembic_version",
        "cities",
        "city_names",
        "countries",
        "country_names",
    )
)
# `PGDMP`, then the archive format version that PostgreSQL 16.x and older do not write.
MAGIC = b"PGDMP\x01\x10"


class TocReader:
    """Reads the header and table of contents of a custom-format dump."""

    def __init__(self, dump: bytes) -> None:
        assert dump.startswith(MAGIC), "Unknown dump format: update this test"
        self._stream = BytesIO(dump[len(MAGIC) :])
        # Revision, then the sizes of integers and offsets, the format and the compression.
        header = self._stream.read(5)
        self._int_size = header[1]
        self._offset_size = header[2]

    def tables_with_data(self) -> set[str]:
        for _ in range(7):  # When the dump was made.
            self._read_int()
        self._skip_strings(3)  # Database name, server and pg_dump versions.
        entries = [self._read_entry() for _ in range(self._read_int())]
        return {tag for tag, kind in entries if kind in {"TABLE DATA", "BLOBS"}}

    def _read_entry(self) -> tuple[str, str]:
        self._read_int()  # Dump id.
        self._read_int()  # Whether it has data.
        self._skip_strings(2)  # Table and object oids.
        tag = self._read_string()
        kind = self._read_string()
        self._read_int()  # Section.
        self._skip_strings(6)  # Statements, namespace, tablespace and access method.
        self._read_int()  # Relation kind.
        self._skip_strings(2)  # Owner and "with oids".
        tuple(iter(self._read_string, None))  # Dependencies, ended by a null string.
        self._stream.read(1 + self._offset_size)  # Where the data is.
        return str(tag), str(kind)

    def _skip_strings(self, count: int) -> None:
        for _ in range(count):
            self._read_string()

    def _read_int(self) -> int:
        sign = self._stream.read(1)
        number = int.from_bytes(self._stream.read(self._int_size), "little")
        return number if sign == b"\x00" else -number

    def _read_string(self) -> str | None:
        length = self._read_int()
        if length < 0:
            return None
        return self._stream.read(length).decode()


@pytest.mark.parametrize("name", ["airports.dump", "cities.dump"])
def test_dump_holds_rows_of_location_tables_only(name: str) -> None:
    tables = TocReader((BACKUPS / name).read_bytes()).tables_with_data()

    assert tables == LOCATION_TABLES
