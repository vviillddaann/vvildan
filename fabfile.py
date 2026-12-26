from fabric import task

my_hosts = ["hostkey"]  # alias from ~/.ssh/config
APP_PATH = "/home/bikmetle/vvildan"


@task(hosts=my_hosts)
def deploy_front(c, branch="dev", commit="", back=False):
    """
    fab deploy-front                       the tip of dev, or of --branch=BRANCH_NAME
    fab deploy-front --commit=SHA          that commit, such as the one CI passed
    fab deploy-front --commit=SHA --back   go back to an older commit
    """
    target = commit or f"origin/{branch}"
    # An older commit would take a newer deploy off the server, so it has to be asked for.
    forward = "true" if back else (
        f'{{ [ "$(git rev-parse {target})" = "$previous" ]'
        f" || ! git merge-base --is-ancestor {target} HEAD"
        f' || {{ echo "Refused: the server has a newer commit than {target}" >&2; false; }}; }}'
    )  # fmt: skip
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

    for command in commands:
        c.run(f"cd {APP_PATH} && {command}")
