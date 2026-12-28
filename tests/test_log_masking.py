"""The VPS logs are read by agents, so users' data must not be in them.

Every name, number and address here is made up.
"""

import json
import os
import shutil
import subprocess
from functools import partial
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError

from tests.factories import FactoryNamespace

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / ".claude/skills/fix/logs.sh"
# Stands in for the VPS: prints the made-up journal as the `api` container's.
FAKE_SSH = """#!/bin/sh
cat >/dev/null
case "$*" in
    *'date -d'*) echo '0000/00/00 00:00:00' ;;
    *journalctl*CONTAINER_NAME=courier-api-1) cat "$FAKE_JOURNAL" ;;
    *'docker compose logs'*' api 2>&1') echo 'api-1  | ERROR in the running container' ;;
esac
"""


def entry(line: str, **fields: str) -> dict:
    """A journal entry as `journalctl -o json` prints it."""
    message = line.encode(errors="surrogateescape")
    # Midnight UTC, 1 January 2026.
    fields = {"__REALTIME_TIMESTAMP": "1767225600000000", **fields}
    try:
        return {"MESSAGE": message.decode(), **fields}
    except UnicodeDecodeError:
        return {"MESSAGE": list(message), **fields}


def part(line: str, ordinal: int, last: bool = False, split: str = "a") -> dict:
    """The entry of one part of a line that Docker split."""
    return entry(
        line,
        CONTAINER_PARTIAL_ID=split,
        CONTAINER_PARTIAL_ORDINAL=str(ordinal),
        CONTAINER_PARTIAL_LAST=str(last).lower(),
    )


def run_script(folder: Path, log: str | list[dict], *args: str) -> str:
    """The script's output for the `api` container, whose log is made up."""
    if isinstance(log, str):
        log = [entry(line) for line in log.removesuffix("\n").split("\n")]
    journal = "".join(f"{json.dumps(fields)}\n" for fields in log)
    (folder / "api.json").write_text(journal)
    env = os.environ | {
        "PATH": f"{folder}:{os.environ['PATH']}",
        "LC_ALL": "C.UTF-8",
        "FAKE_JOURNAL": str(folder / "api.json"),
    }
    process = subprocess.run(
        ["sh", str(SCRIPT), *args],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        errors="surrogateescape",
        check=True,
    )
    section = process.stdout.split("=== docker: api")[1].split("=== docker: bot")[0]
    # Without the rest of the title line.
    return section.split("\n", 1)[1]


@pytest.fixture
def read_logs(tmp_path):
    ssh = tmp_path / "ssh"
    ssh.write_text(FAKE_SSH)
    ssh.chmod(0o755)
    subprocess.run(["git", "init", "--quiet", str(tmp_path)], check=True)
    (tmp_path / ".env").write_text("SUDO_PASSWORD=made-up\n")
    return partial(run_script, tmp_path)


@pytest.mark.parametrize(
    "line",
    [
        "2026/01/01 00:00:00 [warn] 1#1: an upstream response is buffered",
        "2026/01/01 00:00:00 [crit] 1#1: open() failed",
        "2026/01/01 00:00:00 [alert] 1#1: worker process exited",
        "2026/01/01 00:00:00 [emerg] 1#1: bind() failed",
        "2026-01-01 00:00:00.000 UTC [1] PANIC:  could not write to file",
    ],
)
def test_a_severe_line_is_shown(read_logs, line):
    assert line in read_logs(f"{line}\n")


@pytest.mark.parametrize(
    ("line", "private"),
    [
        ("DETAIL:  Failing row contains (7, Jane Madeup, null).", "Jane Madeup"),
        (
            "  [type=int_type, input_value='Jane Madeup, x', input_type=str]",
            "Jane Madeup",
        ),
        ("  input_value={'name': 'Jane Madeup'}", "Jane Madeup"),
        ("  {'loc': ('name',), 'input': 'Jane Madeup', 'url': 'x'}", "Jane Madeup"),
        ('  {"loc": ["name"], "input": "Jane Madeup"}', "Jane Madeup"),
        ('invalid input syntax for type integer: "Jane Madeup"', "Jane Madeup"),
        ('invalid input value for enum status: "Jane Madeup"', "Jane Madeup"),
        ('date/time field value out of range: "99.99.1990"', "99.99.1990"),
        (
            "DataError: invalid input for query argument $2: 'Jane Madeup' (expected int)",
            "Jane Madeup",
        ),
        ("Username: @made_up_user", "made_up_user"),
        ("@MadeUp99 wrote to support", "MadeUp99"),
        ("phone +7 (999) 123-45-67.", "123-45-67"),
        ("phone +995 555 12 34 56", "12 34 56"),
        ("phone +79991234567", "9991234567"),
        ("phone 8 (999) 123 45 67", "123 45 67"),
        ("phone (999) 123-4567", "123-4567"),
        ("phone 8 999 123 45 67", "123 45 67"),
        ("phone 8-999-123-45-67", "123-45-67"),
        ("phone 999-123-4567", "123-4567"),
        ("phone 555 12 34 56", "12 34 56"),
        ("phone 90 123 45 67", "123 45 67"),
        ("users 123456789 987654321", "987654321"),
        ('{"id":123456789}', "123456789"),
        ("topic user-123456789", "123456789"),
        ("Content: {'first_name': 'Jane', 'text': 'at 5 Fake Street'}", "Fake Street"),
        ("https://t.me/made_up_user is gone", "made_up_user"),
        ("User(id=7, first_name='Jane', last_name=None)", "Jane"),
        ('User(last_name="O\'Madeup", is_bot=False)', "Madeup"),
        (r"Message(text='it\'s at 5 Fake Street')", "Fake Street"),
        ("Request(comment='parcel for Jane')", "Jane"),
        ("{'username': 'made_up_user'}", "made_up_user"),
        ("User(password_hash='pbkdf2$made$up')", "made$up"),
        ('{"name": "Jane Madeup"}', "Jane Madeup"),
        ("phone:999-123-4567", "123-4567"),
        ("client 2a01:4f8:c17:1234:5678:9abc:def0:1 left", "9abc"),
        ("client 2001:db8::8a2e:370:7334 left", "8a2e"),
        ("Document(file_name='jane_cv.pdf')", "jane_cv"),
        ("Chat(bio='at 5 Fake Street')", "Fake Street"),
        ('{"description": "at 5 Fake Street"}', "Fake Street"),
        ('{"first_name" : "Jane"}', "Jane"),
        (r'"{\"id\": 7, \"first_name\": \"Jane\"}"', "Jane"),
        (r'"{\\\"text\\\": \\\"at 5 Fake Street\\\"}"', "Fake Street"),
        ("Message(text='at 5 Fake Stre", "Fake Stre"),
        ('{"first_name": "Jane', "Jane"),
        ("Message(text='at 5 Fake Stre\\", "Fake Stre"),
        ("https://t.me/joinchat/MadeUpHash1 expired", "MadeUpHash1"),
        ("https://made_up_user.t.me is gone", "made_up_user"),
        ("https://telegram.dog/made_up_user is gone", "made_up_user"),
        (r'{\'first_name\': "O\'Madeup"}', "Madeup"),
        (r'{"error": "User(first_name=\"Jane\")"}', "Jane"),
        # A byte that is not UTF-8 must not end the masking.
        ("DETAIL:  Failing row contains (\udcd0 Jane Madeup, null).", "Jane Madeup"),
    ],
)
def test_private_data_is_masked(read_logs, line, private):
    output = read_logs(f"api-1  | ERROR {line}\n")

    assert private not in output
    assert "ERROR" in output


@pytest.mark.parametrize(
    "line",
    [
        "api-1  | 2026-12-26 10:00:00,123 ERROR request failed",
        "db-1  | 2026-12-26 10:00:00.123 UTC [45] ERROR:  deadlock detected",
        'frontend-1  | [26/Dec/2026:10:00:00 +0000] "GET /api/matches HTTP/1.1" 500 1234',
        '  File "/app/src/matches/service.py", line 373, in notify ERROR',
        "ERROR in package 2.13.4 after 30 seconds",
        "db-1  | ERROR STATEMENT:  SELECT $1::BIGINT, $2::DATE, $2000::int, a[::2]",
    ],
)
def test_the_rest_of_a_line_is_kept(read_logs, line):
    assert line in read_logs(f"{line}\n")


DB = "db-1  | 2026-12-26 10:00:00.123 UTC [45] "


@pytest.mark.parametrize(
    "start",
    [
        "DETAIL:  Failing row contains (7, ",
        'ERROR:  invalid input syntax for type integer: "',
        'ERROR:  date/time field value out of range: "',
    ],
)
@pytest.mark.parametrize(
    "end",
    [
        f"{DB}STATEMENT:  INSERT INTO messages VALUES ($1)",
        "api-1  | [SQL: INSERT INTO messages VALUES ($1)]",
        "api-1  | The above exception was the direct cause of the following exception:",
        "api-1  | During handling of the above exception, another exception occurred:",
    ],
)
def test_a_value_over_several_lines_is_masked_whole(read_logs, start, end):
    log = (
        f"{DB}ERROR:  insert failed\n"
        f"{DB}{start}made-up first line (hello).\n"
        "db-1  | \tsecond line with an error at 5 Fake Street\n"
        f"{end}\n"
    )

    output = read_logs(log)

    assert "made-up first line" not in output
    assert "Fake Street" not in output
    assert "db-1  | <masked>" in output
    assert end in output


@pytest.mark.parametrize(
    "lines",
    [
        (
            "STATEMENT:  INSERT INTO messages VALUES ('made up",
            "db-1  | \tat 5 Fake Street')",
        ),
        (
            "STATEMENT:  UPDATE users",
            "db-1  | \tSET name = 'at 5 Fake Street'",
        ),
        (
            "STATEMENT:  UPDATE users SET bio = 'x',",
            "db-1  | \tname = 'made up",
            "db-1  | \tat 5 Fake Street'",
        ),
        (
            "DETAIL:  Key (name)=(made up",
            "db-1  | \tat 5 Fake Street) already exists.",
        ),
        (
            "DETAIL:  Key (name)=(Jane (mum)",
            "db-1  | \tat 5 Fake Street) already exists.",
        ),
        (
            "DETAIL:  Key (name)=(hi :) made up",
            'db-1  | \tat 5 Fake Street) is not present in table "users".',
        ),
        (
            "LOG:  x) already exists DETAIL:  Key (name)=(made up",
            "db-1  | \tat 5 Fake Street) already exists.",
        ),
        (
            "STATEMENT:  INSERT INTO m VALUES ('made up Failing row contains (x",
            "db-1  | \tat 5 Fake Street')",
        ),
    ],
)
def test_sql_over_several_lines_is_masked(read_logs, lines):
    record = f"{DB}ERROR:  deadlock detected"
    error = f"{DB}ERROR:  insert failed"
    first, *further = lines
    start = f"{DB}{first}"
    log = "\n".join((error, start, *further, record, ""))

    output = read_logs(log)

    assert "made up" not in output
    assert "Fake Street" not in output
    assert record in output


def test_the_rest_of_a_statement_is_kept(read_logs):
    log = (
        f"{DB}STATEMENT:  SELECT 'Jane' AS error\n"
        "db-1  | \tFROM users WHERE name = 'Jane' AND id = $1\n"
    )

    output = read_logs(log)

    assert "SELECT '<masked>' AS error" in output
    assert "WHERE name = '<masked>' AND id = $1" in output


@pytest.mark.parametrize(
    "line",
    [
        "db-1  | \t[SQL: typed by a user",
        "db-1  | \t2026-12-26 10:00:00 UTC [1] LOG:  typed by a user",
        "db-1  | \tINFO: typed by a user",
        "api-1  | typed by a user, then [SQL: and STATEMENT: ",
        "api-1  | During handling of the parcel",
        "api-1  | INFO: typed by a user",
        "api-1  | ERROR: typed by a user",
        "api-1  | WARNING: typed by a user",
        "bot-1  | ERROR [1] typed by a user",
    ],
)
def test_a_value_cannot_end_its_own_masking(read_logs, line):
    log = (
        f"{DB}DETAIL:  Failing row contains (7, made up\n"
        f"{line}\n"
        "db-1  | \tan error at 5 Fake Street, null).\n"
    )

    output = read_logs(log)

    assert "typed by a user" not in output
    assert "Fake Street" not in output


@pytest.mark.parametrize(
    "record",
    [
        "api-1  | ERROR:    Exception in ASGI application",
        'api-1  | INFO:     "GET /health HTTP/1.1" 500 error',
        "api-1  | WARNING:  Invalid HTTP request received: error",
        "api-1  | ERROR:root:Could not notify",
        "api-1  | ERROR [alembic.util.messaging] failed",
        "bot-1  | INFO:aiogram.event:an error",
        f"{DB}ERROR:  deadlock detected",
    ],
)
def test_masking_a_row_stops_at_the_next_record(read_logs, record):
    log = f"api-1  | ERROR Failing row contains (7, made up).\n{record}\n"

    assert record in read_logs(log)


def test_a_record_that_starts_another_value_is_masked_too(read_logs):
    log = (
        f"{DB}DETAIL:  Failing row contains (7, made up).\n"
        f'{DB}ERROR:  invalid input syntax for type integer: "made up\n'
        'db-1  | \tan error at 5 Fake Street"\n'
    )

    assert "Fake Street" not in read_logs(log)


def test_a_large_error_response_is_still_shown(read_logs):
    output = read_logs('frontend-1  | "GET /api/matches HTTP/1.1" 500 1234567\n')

    assert '" 500 ' in output


def test_the_extra_regex_still_adds_lines(read_logs):
    log = "api-1  | INFO other\napi-1  | INFO match made\n"

    output = read_logs(log, "1h", "match")

    assert "match made" in output
    assert "other" not in output


@pytest.mark.parametrize("filler", ["a", "ф"])
def test_a_long_line_is_cut_in_the_middle(read_logs, filler):
    start = 'frontend-1  | "GET /api/x'
    end = ' HTTP/1.1" 500 1234 "-" "scanner"'

    output = read_logs("".join((start, filler * 5000, end, "\n")))

    line = output.strip()
    assert line.startswith(start)
    assert line.endswith(end)
    assert "bytes cut>" in line
    assert len(line.encode()) < 600


def test_a_cut_request_line_keeps_its_status(read_logs):
    url = "a" * 5000
    agent = "b" * 250

    output = read_logs(f'frontend-1  | "GET /api/{url} HTTP/1.1" 502 157 "-" "{agent}"\n')

    assert '" 502 157 ' in output


def test_a_match_in_the_cut_part_still_shows_the_line(read_logs):
    before = "a " * 400
    after = " b" * 400

    output = read_logs(f"api-1  | start {before}error{after} end\n")

    assert "api-1  | start" in output
    assert "b b end" in output


@pytest.mark.parametrize("padding", range(160, 201, 4))
def test_a_line_is_masked_before_it_is_cut(read_logs, padding):
    before = "." * padding
    after = "." * 600

    output = read_logs(f"api-1  | ERROR {before}jane.madeup@example.com {after}\n")

    assert "jane" not in output
    assert "bytes cut>" in output


def test_separators_are_left_out(read_logs):
    # Further apart than the 25 lines of context, so grep would put a separator between them.
    context = "api-1  | INFO ok\n" * 30
    group = f"api-1  | ERROR failed\n{context}"

    output = read_logs(group * 3)

    assert output.count("ERROR failed") == 3
    assert "--" not in output.splitlines()


@pytest.mark.parametrize(("lines", "cut"), [(150, False), (151, True)])
def test_a_cut_section_says_so(read_logs, lines, cut):
    log = "".join(f"api-1  | ERROR number {index}.\n" for index in range(lines))

    output = read_logs(log).strip().splitlines()

    notice = f"Section cut: only the last 150 of {lines} lines are shown."
    assert (notice in output) is cut
    assert len(output) == 150 + cut
    first, last = lines - 150, lines - 1
    assert output[-150] == f"api-1  | ERROR number {first}."
    assert output[-1] == f"api-1  | ERROR number {last}."


def test_no_match_is_said_so(read_logs):
    output = read_logs("api-1  | INFO ok\n")

    assert output.strip() == "No matching lines since 24h."


def test_an_empty_journal_is_not_taken_for_a_clean_log(read_logs):
    assert read_logs([]).strip() == "No lines at all since 24h."


def test_a_section_says_how_far_back_it_goes(read_logs, tmp_path):
    later = entry("ERROR failed", __REALTIME_TIMESTAMP="1767312000000000")

    read_logs([entry("INFO ok"), later])

    output = subprocess.run(
        ["sh", str(SCRIPT)],
        cwd=tmp_path,
        env=os.environ
        | {
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "FAKE_JOURNAL": str(tmp_path / "api.json"),
        },
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "=== docker: api, lines from 2026-01-01 00:00 UTC\n" in output


# For the check after a deploy, which the errors of the removed containers would mislead.
def test_only_the_running_container_can_be_read(read_logs):
    output = read_logs("ERROR in a removed container\n", "--running", "10m")

    assert output.strip() == "api-1  | ERROR in the running container"


def test_a_split_line_is_masked_whole(read_logs):
    journal = [
        part("ERROR failed: text='made up ", 1),
        entry("INFO from the other stream"),
        part("at 5 Fake ", 2),
        part("Street' end", 3, last=True),
    ]

    output = read_logs(journal)

    assert "ERROR failed: text=<masked> end" in output
    assert "Fake" not in output
    assert "Street" not in output


# Such as at the start of the period: what names the value was in the part that is not there.
def test_a_split_line_without_its_start_is_left_out(read_logs):
    journal = [
        part("an error at 5 Fake ", 2),
        part("Street'", 3, last=True),
        entry("ERROR failed"),
    ]

    assert read_logs(journal).strip() == "ERROR failed"


def test_a_split_line_without_its_end_is_shown(read_logs):
    assert "ERROR cut off" in read_logs([part("ERROR cut off", 1)])


@pytest.mark.parametrize("regex", ["[", "("])
def test_a_failed_search_does_not_look_like_a_clean_log(read_logs, regex):
    with pytest.raises(subprocess.CalledProcessError) as error:
        read_logs("api-1  | ERROR failed\n", "1h", regex)

    assert "No matching lines" not in error.value.stdout
    assert "the log was not searched" in error.value.stderr


# A byte that is not UTF-8 must not make grep take the line for binary data and leave it out.
def test_a_line_with_a_broken_byte_is_shown(read_logs):
    line = "api-1  | ERROR made \udcd0 up"

    assert line in read_logs(f"{line}\n")


def test_the_extra_regex_ignores_case_in_any_language(read_logs):
    output = read_logs("api-1  | INFO Ошибка\n", "1h", "ошибка")

    assert "Ошибка" in output


@pytest.mark.parametrize(("tool", "program"), [("awk", "Failing row"), ("sed", "<bot-token>")])
def test_a_failed_masking_step_stops_the_script(read_logs, tmp_path, tool, program):
    # Stands in for the tool that masks, and fails; the tool's other uses work.
    real = shutil.which(tool)
    fake = tmp_path / tool
    fake.write_text(
        f"""#!/bin/sh
case "$*" in *'{program}'*) exit 4 ;; esac
exec {real} "$@"
"""
    )
    fake.chmod(0o755)

    with pytest.raises(subprocess.CalledProcessError) as error:
        read_logs("api-1  | ERROR failed\n")

    assert error.value.returncode == 4
    assert "No matching lines" not in error.value.stdout
    assert "the log is not shown" in error.value.stderr


@pytest.mark.asyncio
async def test_database_errors_leave_out_parameters(factory: FactoryNamespace):
    await factory.User(tg_id=1)

    with pytest.raises(IntegrityError) as error:
        await factory.User(tg_id=1, name="Jane Madeup")

    assert "Jane Madeup" not in str(error.value)
