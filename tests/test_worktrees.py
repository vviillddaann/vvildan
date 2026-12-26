"""The task board and the deploy work from a git worktree, not only from the main checkout."""

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import fabfile

ROOT = Path(__file__).parent.parent
CARD = "Tasks - try a worktree.md"
BRANCH = "task/tasks-try-a-worktree"

# Stands in for `node`: answers the courier MCP calls and records them.
FAKE_NODE = f"""#!{sys.executable}
import json, sys
from pathlib import Path

call = json.loads(sys.stdin.readline())["params"]
log = Path(sys.argv[1]).parent / "calls.jsonl"
with log.open("a") as calls:
    calls.write(json.dumps(call) + "\\n")
text = json.dumps([{{"name": {CARD!r}}}]) if call["name"] == "list_doing" else "Moved"
print(json.dumps({{"result": {{"content": [{{"text": text}}]}}}}))
"""


def without_git_and_notes(environ):
    """Drop the caller's settings for git and for the notes repo."""
    cleaned = dict(environ)
    for name in environ:
        if name.startswith(("GIT_", "NOTES_")):
            cleaned.pop(name)
    return cleaned


@pytest.fixture
def env(tmp_path):
    """Environment without the caller's git settings, with the fake `node` first on PATH."""
    node = tmp_path / "bin" / "node"
    node.parent.mkdir()
    node.write_text(FAKE_NODE)
    node.chmod(0o755)
    cleaned = without_git_and_notes(os.environ)
    system_path = os.environ["PATH"]
    cleaned["PATH"] = f"{node.parent}{os.pathsep}{system_path}"
    cleaned["GIT_CONFIG_GLOBAL"] = os.devnull
    cleaned["GIT_CONFIG_NOSYSTEM"] = "1"
    for role in ("AUTHOR", "COMMITTER"):
        cleaned[f"GIT_{role}_NAME"] = "test"
        cleaned[f"GIT_{role}_EMAIL"] = "test@example.com"
    return cleaned


def run(env, cwd, *command, stdin=None):
    options = {"cwd": cwd, "env": env, "input": stdin, "text": True}
    process = subprocess.run(command, capture_output=True, **options)
    assert process.returncode == 0, process.stderr
    return process.stdout.strip()


def make_notes_repo(notes):
    (notes / "mcp").mkdir(parents=True)
    (notes / ".env").write_text("COURIER_MCP_USER=u\nCOURIER_MCP_PASSWORD=p\n")


def make_clone(tmp_path, env):
    """Make a clone that has the board scripts on `dev`, pushed to its own origin."""
    main = tmp_path / "project"
    run(env, tmp_path, "git", "init", "--bare", "--initial-branch=dev", "origin.git")
    run(env, tmp_path, "git", "clone", "origin.git", main.name)
    (main / ".claude").mkdir()
    for name in ("task.py", "courier-mcp.sh"):
        shutil.copy(ROOT / ".claude" / name, main / ".claude" / name)
    run(env, main, "git", "add", ".")
    run(env, main, "git", "commit", "-m", "Start")
    run(env, main, "git", "push", "origin", "dev")
    return main


@pytest.fixture
def worktree(tmp_path, env):
    """A clone with a worktree inside it, as Claude Code makes one, beside the notes repo."""
    make_notes_repo(tmp_path / "obsidian-vps")
    main = make_clone(tmp_path, env)
    path = main / ".claude" / "worktrees" / "one"
    run(env, main, "git", "worktree", "add", "-b", "one", str(path))
    return path


def calls(worktree):
    log = worktree.parents[3] / "obsidian-vps" / "mcp" / "calls.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()]


def test_courier_mcp_finds_the_notes_repo_from_a_worktree(worktree, env):
    request = json.dumps({"params": {"name": "list_todo"}})
    run(env, worktree, "sh", ".claude/courier-mcp.sh", stdin=f"{request}\n")

    assert calls(worktree) == [{"name": "list_todo"}]


def test_task_is_finished_from_a_worktree(worktree, env):
    """The steps of ship.md: `dev` stays checked out in the main folder throughout."""
    main = worktree.parents[2]
    run(env, worktree, sys.executable, ".claude/task.py", "start", CARD)
    (worktree / "work.txt").write_text("done")
    run(env, worktree, "git", "add", ".")
    run(env, worktree, "git", "commit", "-m", "Do the work")
    # What merging the pull request does.
    run(env, worktree, "git", "push", "origin", f"{BRANCH}:dev")

    run(env, worktree, "git", "fetch", "origin")
    run(env, worktree, "git", "switch", "--detach", "origin/dev")
    output = run(env, worktree, sys.executable, ".claude/task.py", "done")

    assert f"Deleted {BRANCH}" in output
    assert run(env, main, "git", "branch", "--list", BRANCH) == ""
    moved = calls(worktree)[-1]
    assert moved["name"] == "move_doing"
    assert "Do the work" in moved["arguments"]["comment"]


def deploy(order, name):
    with fabfile.deploy_lock():
        order.append(name)


def test_second_deploy_waits_for_the_first(worktree, monkeypatch):
    main = worktree.parents[2]
    order = []
    waiting = threading.Event()
    monkeypatch.setattr(fabfile.logging, "warning", lambda message: waiting.set())

    monkeypatch.chdir(worktree)
    with fabfile.deploy_lock():
        monkeypatch.chdir(main)
        thread = threading.Thread(target=deploy, args=(order, "second"))
        thread.start()
        assert waiting.wait(timeout=30)
        order.append("first")
    thread.join(timeout=10)

    assert order == ["first", "second"]


class LocalServer:
    """Stands in for the VPS connection: runs the deploy commands in a local checkout."""

    def __init__(self, env):
        self.env = env

    def run(self, command):
        subprocess.run(["sh", "-c", command], env=self.env, check=True)


@pytest.fixture
def server(worktree, env, tmp_path, monkeypatch):
    """A checkout standing for the VPS, one commit ahead of `start`, with `docker` faked."""
    docker = tmp_path / "bin" / "docker"
    docker.write_text("#!/bin/sh\n")
    docker.chmod(0o755)
    main = worktree.parents[2]
    run(env, main, "git", "tag", "start")
    run(env, main, "git", "commit", "--allow-empty", "-m", "Newer")
    run(env, main, "git", "push", "origin", "dev")
    monkeypatch.setattr(fabfile, "APP_PATH", str(main))
    monkeypatch.chdir(worktree)
    return main


def test_going_back_leaves_a_later_deploy_alone(server, env):
    deployed = run(env, server, "git", "rev-parse", "HEAD")

    with pytest.raises(subprocess.CalledProcessError):
        fabfile.deploy_dev.body(LocalServer(env), commit="start", back=True, replacing="start")

    assert run(env, server, "git", "rev-parse", "HEAD") == deployed


def test_going_back_from_the_failed_deploy(server, env):
    deployed = run(env, server, "git", "rev-parse", "HEAD")

    fabfile.deploy_dev.body(LocalServer(env), commit="start", back=True, replacing=deployed)

    assert run(env, server, "git", "log", "-1", "--format=%s") == "Start"
