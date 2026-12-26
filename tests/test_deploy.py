"""Run the deploy commands in a local checkout, with real git and a `docker` that only records."""

import os
import subprocess

import pytest

from fabfile import APP_PATH, deploy_front

STUB = """#!/bin/sh
echo "$2" >> "{log}"
[ "$2" != "$FAILING" ]
"""


class Server:
    """Stands in for the VPS: a checkout of `dev` in a temporary folder."""

    def __init__(self, root):
        self.root = root
        self.output = []
        self.log = root / "docker.log"
        stub = root / "bin" / "docker"
        stub.parent.mkdir()
        stub.write_text(STUB.format(log=self.log))
        stub.chmod(0o755)
        outside_git = [key for key in os.environ if not key.startswith("GIT_")]
        self.env = {key: os.environ[key] for key in outside_git}
        self.env.update(
            PATH=f"{stub.parent}:{os.environ['PATH']}",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_AUTHOR_NAME="test",
            GIT_AUTHOR_EMAIL="test@example.com",
            GIT_COMMITTER_NAME="test",
            GIT_COMMITTER_EMAIL="test@example.com",
        )
        self.sh("git init -q --bare -b dev origin.git && git clone -q origin.git work")
        self.old = self.commit("old")
        self.sh("git clone -q origin.git app")

    def sh(self, command, cwd=None):
        return subprocess.run(
            ["sh", "-c", command],
            cwd=cwd or self.root,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(self, name):
        """Add a commit to `dev` on origin and return its hash."""
        work = self.root / "work"
        self.sh(f"git checkout -q -B dev && echo {name} > {name} && git add {name}", work)
        self.sh(f"git commit -qm {name} && git push -q origin dev", work)
        return self.sh("git rev-parse HEAD", work)

    def run(self, command):
        """What Fabric's connection does: run the command, and raise if it fails."""
        assert APP_PATH in command
        local = command.replace(APP_PATH, str(self.root / "app"))
        self.output.append(self.sh(local))

    def deploy(self, failing="", **options):
        self.env["FAILING"] = failing
        deploy_front.body(self, **options)

    def head(self):
        return self.sh("git rev-parse HEAD", self.root / "app")

    def docker(self):
        return self.log.read_text().split() if self.log.exists() else []


@pytest.fixture
def server(tmp_path):
    return Server(tmp_path)


def test_deploys_the_tip_of_dev_by_default(server):
    tip = server.commit("new")

    server.deploy()

    assert server.head() == tip
    assert server.docker()[:3] == ["build", "down", "up"]


def test_prints_first_the_commit_to_go_back_to(server):
    server.commit("new")

    server.deploy()

    assert server.output[0] == server.old


def test_a_failed_build_leaves_the_old_app_and_checkout(server):
    server.commit("broken")

    with pytest.raises(subprocess.CalledProcessError):
        server.deploy(failing="build")

    assert server.docker() == ["build"]
    assert server.head() == server.old


def test_deploys_the_given_commit(server):
    passed = server.commit("passed")
    server.commit("still-in-ci")

    server.deploy(commit=passed)

    assert server.head() == passed


def test_deploys_the_same_commit_again(server):
    server.deploy(commit=server.old)

    assert server.docker()[:3] == ["build", "down", "up"]


def test_refuses_a_commit_older_than_the_deployed_one(server):
    older = server.commit("older")
    newer = server.commit("newer")
    server.deploy()
    server.log.unlink()

    with pytest.raises(subprocess.CalledProcessError):
        server.deploy(commit=older)

    assert server.head() == newer
    assert server.docker() == []


def test_goes_back_when_asked(server):
    server.commit("new")
    server.deploy()

    server.deploy(commit=server.old, back=True)

    assert server.head() == server.old
