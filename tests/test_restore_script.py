"""scripts/restore_backup.sh, run with a stand-in for docker."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "restore_backup.sh"
# Like `docker compose exec -T`, it reads whatever is on stdin, whether the command needs it or not.
FAKE_DOCKER = """#!/bin/sh
case "$*" in
    "compose ps "*) echo db ;;
    *pg_restore*) cat >"$RESTORED" ;;
    *) cat >/dev/null; printf courier ;;
esac
"""


def restore(
    tmp_path: Path,
    answer: str,
    *,
    with_path: bool = True,
    script: Path = SCRIPT,
    dump_argument: str | None = None,
) -> tuple[subprocess.CompletedProcess[str], Path]:
    docker = tmp_path / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o700)
    dump = tmp_path / "backup.dump"
    dump.write_text("dump contents")
    restored = tmp_path / "restored"
    search_path = os.pathsep.join((str(tmp_path), os.environ["PATH"]))
    env = {"PATH": search_path, "RESTORED": str(restored)}
    command = ["sh", str(script)]
    if with_path:
        command.append(dump_argument or str(dump))
    process = subprocess.run(
        command,
        input=answer,
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=30,
    )
    return process, restored


def test_piped_confirmation_restores_the_backup(tmp_path: Path) -> None:
    process, restored = restore(tmp_path, "y\n")

    assert process.returncode == 0, process.stderr
    assert "into database 'courier'" in process.stdout
    assert restored.read_text() == "dump contents"


@pytest.mark.parametrize("answer", ["n\n", "\n", ""])
def test_nothing_is_restored_without_a_yes(tmp_path: Path, answer: str) -> None:
    _, restored = restore(tmp_path, answer)

    assert not restored.exists()


def test_without_a_path_it_prints_the_usage(tmp_path: Path) -> None:
    process, restored = restore(tmp_path, "y\n", with_path=False)

    assert process.returncode != 0
    assert "Usage:" in process.stderr
    assert not restored.exists()


@pytest.mark.parametrize("same_name_in_project", [False, True])
def test_relative_path_restores_the_file_in_the_calling_folder(
    tmp_path: Path, same_name_in_project: bool
) -> None:
    project = tmp_path / "project"
    script = project / "scripts" / SCRIPT.name
    script.parent.mkdir(parents=True)
    shutil.copy(SCRIPT, script)
    if same_name_in_project:
        (project / "backup.dump").write_text("another dump")

    process, restored = restore(tmp_path, "y\n", script=script, dump_argument="backup.dump")

    assert process.returncode == 0, process.stderr
    assert restored.read_text() == "dump contents"
