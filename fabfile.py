import fcntl
import logging
import subprocess
from contextlib import contextmanager
from pathlib import Path

from fabric import task

my_hosts = ["hostkey"]  # alias from ~/.ssh/config
APP_PATH = "/home/bikmetle/vvildan"


@contextmanager
def deploy_lock():
    """Let one deploy run at a time on this machine, from whichever git worktree."""
    command = ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"]
    git_dir = subprocess.check_output(command, text=True).strip()
    with Path(git_dir, "deploy.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logging.warning("Another deploy is running. Waiting for it to finish.")
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@task(hosts=my_hosts)
def deploy_dev(c, branch="dev", commit="", back=False, replacing=""):
    """
    fab deploy-dev                       the tip of dev, or of --branch=BRANCH_NAME
    fab deploy-dev --commit=SHA          that commit, such as the one CI passed
    fab deploy-dev --commit=SHA --back   go back to an older commit
    fab deploy-dev --commit=OLD --back --replacing=SHA   only if the server is still on SHA
    """
    target = commit or f"origin/{branch}"
    # An older commit would take a newer deploy off the server, so it has to be asked for.
    forward = "true" if back else (
        f'{{ [ "$(git rev-parse {target})" = "$previous" ]'
        f" || ! git merge-base --is-ancestor {target} HEAD"
        f' || {{ echo "Refused: the server has a newer commit than {target}" >&2; false; }}; }}'
    )  # fmt: skip
    if replacing:
        # Another session may have deployed since: going back must not take that away.
        forward = (
            f'{{ [ "$previous" = "$(git rev-parse {replacing})" ]'
            f' || {{ echo "Refused: the server is no longer on {replacing}" >&2; false; }}; }}'
            f" && {forward}"
        )
    commands = [
        "git rev-parse HEAD",  # printed first: the commit to go back to
        # A failed build stops here, with the old containers running, and puts the checkout
        # back, so that it keeps naming the commit that runs.
        f"previous=$(git rev-parse HEAD) && git fetch origin && {forward}"
        f" && git reset --hard {target}"
        ' && { docker compose build || { git reset --hard "$previous"; false; }; }',
        "docker compose down --remove-orphans",
        "docker compose up -d",
        "docker image prune -f",
        "docker builder prune -f",
    ]

    with deploy_lock():
        for command in commands:
            c.run(f"cd {APP_PATH} && {command}")
