"""Run the deploy commands in a local checkout, with real git and a `docker` that only records."""

import fcntl
import os
import re
import subprocess
import time
from types import SimpleNamespace

import pytest

from fabfile import APP_PATH, deploy_dev

# Like `docker compose`, it reports on stderr. `down` waits for the file named in $HOLD.
STUB = """#!/bin/sh
echo "$2" >> "{log}"
echo "docker $*" >&2
if [ "$2" = down ] && [ -n "$HOLD" ]; then
    while [ ! -e "$HOLD" ]; do sleep 0.05; done
fi
[ "$2" != "$FAILING" ]
"""


def localize(server, command):
    """Turn a command for the VPS into one for the local checkout."""
    assert APP_PATH in command
    return command.replace(APP_PATH, str(server.root / "app"))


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
        try:
            self.output.append(self.sh(localize(self, command)))
        except subprocess.CalledProcessError as error:
            self.output.append(error.stdout.strip())
            raise

    def deploy(self, failing="", **options):
        self.env["FAILING"] = failing
        deploy_dev.body(self, **options)

    def head(self):
        return self.sh("git rev-parse HEAD", self.root / "app")

    def docker(self):
        return self.log.read_text().split() if self.log.exists() else []


def start_deploy(server, **env):
    """Start a deploy as a separate process, for a test to interfere with."""
    sent = []
    deploy_dev.body(SimpleNamespace(run=sent.append))
    return subprocess.Popen(
        ["sh", "-c", localize(server, sent[0])],
        cwd=server.root,
        env={**server.env, "FAILING": "", **env},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def recorded(server):
    """The last commit the server notes as having come up."""
    return (server.root / "app" / ".git" / "deployed").read_text().strip()


def printed(server):
    """The commit that a deploy named to go back to."""
    found = re.search(r"^Go back to: (\S+)$", server.output[0], re.MULTILINE)
    return found.group(1) if found else ""


@pytest.fixture
def server(tmp_path):
    return Server(tmp_path)


def test_deploys_the_tip_of_dev_by_default(server):
    tip = server.commit("new")

    server.deploy()

    assert server.head() == tip
    assert server.docker()[:3] == ["build", "down", "up"]


def test_names_the_commit_to_go_back_to(server):
    server.commit("new")

    server.deploy()

    assert printed(server) == server.old


def test_a_failed_up_keeps_the_commit_to_go_back_to(server):
    server.commit("broken")
    with pytest.raises(subprocess.CalledProcessError):
        server.deploy(failing="up")
    server.output.clear()

    with pytest.raises(subprocess.CalledProcessError):
        server.deploy(failing="up")

    assert printed(server) == server.old


def test_an_interrupted_deploy_keeps_the_commit_to_go_back_to(server):
    good = server.commit("good")
    server.deploy()
    unbuilt = server.commit("unbuilt")
    # What a connection lost during the build leaves behind.
    server.sh(f"git fetch -q && git reset -q --hard {unbuilt}", server.root / "app")
    server.output.clear()

    server.deploy()

    assert printed(server) == good


def test_a_refused_deploy_prints_no_commit_to_go_back_to(server):
    older = server.commit("older")
    server.commit("newer")
    server.deploy()
    server.output.clear()

    with pytest.raises(subprocess.CalledProcessError):
        server.deploy(commit=older)

    assert printed(server) == ""


def test_a_failed_build_leaves_the_old_app_and_checkout(server):
    server.commit("broken")

    with pytest.raises(subprocess.CalledProcessError):
        server.deploy(failing="build")

    assert server.docker() == ["build"]
    assert server.head() == server.old
    assert recorded(server) == server.old


def test_a_connection_lost_during_the_restart_does_not_stop_it(server):
    tip = server.commit("new")
    release = server.root / "release"
    process = start_deploy(server, HOLD=str(release))
    while "down" not in server.docker():
        assert process.poll() is None
        time.sleep(0.05)

    process.stdout.close()
    process.stderr.close()
    release.touch()
    process.wait(timeout=30)

    assert server.docker()[:3] == ["build", "down", "up"]
    assert recorded(server) == tip


def test_a_deploy_waits_for_the_one_running_on_the_server(server):
    tip = server.commit("new")
    with (server.root / "app" / ".git" / "deploy.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        process = start_deploy(server)

        assert "Waiting" in process.stderr.readline()
        assert server.head() == server.old
        assert server.docker() == []

    process.communicate(timeout=30)

    assert process.returncode == 0
    assert server.head() == tip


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
    assert recorded(server) == server.old
