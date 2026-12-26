from fabric import task

my_hosts = ["hostkey"]  # alias from ~/.ssh/config


@task(hosts=my_hosts)
def deploy_front(c, branch="dev", commit=""):
    """
    fab deploy-front                the tip of dev, or of --branch=BRANCH_NAME
    fab deploy-front --commit=SHA   that commit: the one CI passed, or the one to go back to
    """
    app_path = "/home/bikmetle/vvildan"
    target = commit or f"origin/{branch}"
    commands = [
        "git rev-parse HEAD",  # printed first: the commit to go back to
        f"git fetch origin && git reset --hard {target}",
        "docker compose build",  # a failed build stops here, with the old containers running
        "docker compose down --remove-orphans",
        "docker compose up -d",
        "docker image prune -f",
        "docker builder prune -f",
    ]

    for command in commands:
        c.run(f"cd {app_path} && {command}")
