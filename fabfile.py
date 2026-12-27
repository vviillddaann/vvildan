import shlex

from fabric import task

my_hosts = ["hostkey"]  # alias from ~/.ssh/config
APP_PATH = "/home/bikmetle/vvildan"
LOCK = ".git/deploy.lock"

# Runs on the server as one script, so that the lock covers the whole deploy. The record
# .git/deployed names the last commit that came up, and it is the commit to go back to. The
# checkout cannot tell that: a failed or interrupted deploy leaves it on a commit that never ran.
SCRIPT = """
set -e
target=$1 back=$2 replacing=$3
refuse() { echo "Refused: $1" >&2; exit 1; }

previous=$(git rev-parse HEAD)
[ -s .git/deployed ] || echo "$previous" >.git/deployed
git fetch origin
# Another session may have deployed since: going back must not take that away.
if [ -n "$replacing" ] && [ "$previous" != "$(git rev-parse "$replacing")" ]; then
    refuse "the server is no longer on $replacing"
fi
# An older commit would take a newer deploy off the server, so it has to be asked for.
if [ -z "$back" ] && [ "$(git rev-parse "$target")" != "$previous" ] &&
    git merge-base --is-ancestor "$target" HEAD; then
    refuse "the server has a newer commit than $target"
fi

cat .git/deployed  # printed first: the commit to go back to
git reset --hard "$target"
# A failed build stops here, with the old containers running, and puts the checkout back.
docker compose build || { git reset --hard "$previous"; exit 1; }

# Written to a file, not to the connection: losing it must not stop the deploy while the
# app is down.
if { docker compose down --remove-orphans && docker compose up -d; } >.git/deploy.log 2>&1; then
    git rev-parse HEAD >.git/deployed
    cat .git/deploy.log
else
    cat .git/deploy.log >&2
    exit 1
fi
docker image prune -f
docker builder prune -f
"""


@task(hosts=my_hosts)
def deploy_dev(c, branch="dev", commit="", back=False, replacing=""):
    """
    fab deploy-dev                       the tip of dev, or of --branch=BRANCH_NAME
    fab deploy-dev --commit=SHA          that commit, such as the one CI passed
    fab deploy-dev --commit=SHA --back   go back to an older commit
    fab deploy-dev --commit=OLD --back --replacing=SHA   only if the server is still on SHA
    """
    target = commit or f"origin/{branch}"
    arguments = [SCRIPT, "deploy", target, "yes" if back else "", replacing]
    waiting = "Another deploy is running. Waiting for it to finish."
    # -o keeps the lock out of the programs the script starts, which could outlive it.
    c.run(
        f"cd {APP_PATH}"
        f" && {{ flock -n {LOCK} true || echo {shlex.quote(waiting)} >&2; }}"
        f" && flock -o {LOCK} sh -c {shlex.join(arguments)}"
    )
