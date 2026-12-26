import pytest

from fabfile import deploy_front


class FakeHost:
    """Records the commands a deploy would run, and fails the one that contains `failing`."""

    def __init__(self, failing=""):
        self.commands = []
        self.failing = failing

    def run(self, command):
        self.commands.append(command.split(" && ", 1)[1])
        if self.failing and self.failing in command:
            raise RuntimeError("command failed")


def deploy(host, **options):
    deploy_front.body(host, **options)
    return host.commands


def test_a_failed_build_leaves_the_app_running():
    host = FakeHost(failing="build")

    with pytest.raises(RuntimeError):
        deploy(host)

    assert "docker compose down --remove-orphans" not in host.commands


def test_deploys_dev_by_default():
    assert "git reset --hard origin/dev" in " ".join(deploy(FakeHost()))


def test_deploys_the_given_commit():
    commands = deploy(FakeHost(), commit="abc1234")

    assert "git fetch origin && git reset --hard abc1234" in commands


def test_prints_the_commit_to_go_back_to_before_changing_it():
    assert deploy(FakeHost())[0] == "git rev-parse HEAD"
