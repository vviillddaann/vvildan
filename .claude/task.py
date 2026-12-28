#!/usr/bin/env python3
"""Tie the courier task board to git branches.

python3 .claude/task.py start "<note file name>"   switch to the card's branch, creating it
python3 .claude/task.py done                       for branches merged into origin/dev: move the
                                                   card to done with what was done, and delete
                                                   the branch
"""

import fcntl
import json
import re
import subprocess
import sys
from pathlib import Path

MCP = Path(__file__).with_name("courier-mcp.sh")
# What GitHub has. A merge into the local `dev` alone does not finish a task: deleting its branch
# then would close its pull request as unmerged.
DEV = "origin/dev"


def branch_name(note: str) -> str:
    """'12 Fix login.md' -> 'task/12-fix-login'. Empty if the name has no letters or digits."""
    title = re.sub(r"\.md$", "", note.strip(), flags=re.IGNORECASE).lower()
    slug = re.sub(r"[\W_]+", "-", title).strip("-")[:60].rstrip("-")
    return f"task/{slug}" if slug else ""


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], capture_output=True, text=True)
    if result.returncode:
        sys.exit(result.stderr.strip())
    return result.stdout.strip()


def courier(tool: str, **arguments: str) -> str:
    """Call one tool of the courier MCP server."""
    call = {"name": tool, "arguments": arguments}
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call}
    result = subprocess.run(
        ["sh", str(MCP)],
        input=json.dumps(request) + "\n",
        capture_output=True,
        text=True,
        timeout=60,
    )
    if not result.stdout:
        sys.exit(f"The courier MCP did not answer: {result.stderr.strip()}")
    reply = json.loads(result.stdout.splitlines()[0])["result"]
    text = reply["content"][0]["text"]
    if reply.get("isError"):
        sys.exit(f"{tool} failed: {text}")
    return text


def start(note: str) -> None:
    branch = branch_name(note)
    if not branch:
        sys.exit(f"No letters or digits in the note name: {note!r}")

    if git("branch", "--show-current") == branch:
        print(f"Already on {branch}")
        return
    if git("status", "--porcelain", "--untracked-files=no"):
        sys.exit("There are uncommitted changes. Commit or stash them first.")

    git("fetch", "origin")
    if git("branch", "--all", "--list", branch, f"origin/{branch}"):
        git("switch", branch)
        print(f"Switched to existing {branch}")
    else:
        git("switch", "--no-track", "--create", branch, "origin/dev")
        print(f"Created {branch} from origin/dev")


def is_ancestor(commit: str, ref: str) -> bool:
    command = ["git", "merge-base", "--is-ancestor", commit, ref]
    return subprocess.run(command, capture_output=True).returncode == 0


def has_commits(branch: str) -> bool:
    """True if commits were made on the branch.

    A branch that was only just created is also part of dev, so ancestry alone does not show
    that it was merged.
    """
    log = git("reflog", "show", "--format=%gs", f"refs/heads/{branch}")
    return any(line.startswith("commit") for line in log.splitlines())


def merged_branches() -> list[str]:
    """Task branches that are part of origin/dev. Says why one merged only here is kept."""
    merged = []
    for branch in git("for-each-ref", "--format=%(refname:short)", "refs/heads/task/").split():
        if not has_commits(branch):
            continue
        if is_ancestor(branch, DEV):
            merged.append(branch)
        elif is_ancestor(branch, "dev"):
            print(
                f"Kept {branch}: it is merged into dev here, but not into origin/dev. If its "
                "pull request is already merged, run git fetch, then done again. If not, merge "
                "it on GitHub, which takes changes to dev only that way: check what only the "
                "local dev has (git log origin/dev..dev), undo the local merge (on dev: git "
                "reset --keep origin/dev, which drops all of that), push the branch, merge the "
                "pull request, then git pull."
            )
    return merged


def branch_base(tip: str, reflog: list[list[str]]) -> str:
    """The dev commit that the branch's own work starts from. `reflog` is newest first."""
    for line in git("log", "--merges", "--format=%H %P", f"{tip}..{DEV}").splitlines():
        _, first, *others = line.split()
        if tip in others:
            return git("merge-base", first, tip)
    # Fast-forwarded: the last rebase target, else the commit the branch was created from.
    for _, _, subject in reflog:
        if subject.startswith("rebase") and (onto := re.search(r" onto ([0-9a-f]+)$", subject)):
            return onto.group(1)
    return reflog[-1][0]


def github_url() -> str:
    found = re.search(r"github\.com[:/](.+?)(?:\.git)?/?$", git("config", "remote.origin.url"))
    return f"https://github.com/{found.group(1)}" if found else ""


def describe(branch: str) -> str:
    """Markdown for the done card: the branch, its dates and what its commits did."""
    tip = git("rev-parse", branch)
    log = git("reflog", "show", "--date=short", "--format=%H%x09%gd%x09%gs", f"refs/heads/{branch}")
    reflog = [line.split("\t", 2) for line in log.splitlines()]
    base = branch_base(tip, reflog)
    url = github_url()

    records = git(
        "log", "--first-parent", "--no-merges", "--reverse",
        "--format=%H%x00%cs%x00%s%x00%b%x01", f"{base}..{tip}",
    )  # fmt: skip
    work, last_commit = [], ""
    for record in filter(None, records.split("\x01")):
        sha, last_commit, subject, body = record.strip("\n").split("\x00")
        link = f" ([{sha[:7]}]({url}/commit/{sha}))" if url else ""
        work.append(f"- {subject}{link}")
        work += [
            f"  {line}"
            for line in body.splitlines()
            if line.strip() and not re.match(r"(?i)(co-authored-by|signed-off-by):|🤖", line)
        ]

    # A link by commit, not by branch name: it keeps working after the branch is deleted.
    name = f"[`{branch}`]({url}/compare/{base}...{tip})" if url else f"`{branch}`"
    started = reflog[-1][1].partition("@{")[2].rstrip("}")
    return "\n".join(
        [
            f"- Branch: {name}",
            f"- Started: {started}",
            f"- Last commit: {last_commit}",
            "",
            "### What was done",
            "",
            *work,
            "",
            git("diff", "--shortstat", base, tip),
        ]
    )


def done() -> None:
    # One run at a time: sessions finishing together would otherwise move the same card.
    with Path(git("rev-parse", "--git-common-dir"), "task-done.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        finish_merged()


def finish_merged() -> None:
    merged = merged_branches()
    if not merged:
        return  # nothing to do, so no network calls on an ordinary merge

    git("fetch", "--prune", "origin")
    listing = courier("list_doing")
    cards: dict[str, list[str]] = {}
    for row in json.loads(listing) if listing.startswith("[") else []:
        cards.setdefault(branch_name(row["name"]), []).append(row["name"])

    for branch in merged:
        matching = cards.get(branch, [])
        remote = git("for-each-ref", "--format=%(objectname)", f"refs/remotes/origin/{branch}")
        if len(matching) != 1:
            print(f"Kept {branch}: {len(matching)} cards in doing match it, expected 1.")
        elif path := git("for-each-ref", "--format=%(worktreepath)", f"refs/heads/{branch}"):
            print(f"Kept {branch}: it is checked out in {path}. Switch away there and run again.")
        elif remote and not is_ancestor(remote, DEV):
            print(f"Kept {branch}: origin/{branch} has commits that are not in dev.")
        else:
            # Each step can be repeated, so a failure is fixed by running `done` again.
            if remote:
                lease = f"--force-with-lease={branch}:{remote}"
                git("push", lease, "origin", f":{branch}")
            comment = describe(branch)
            reply = courier("move_doing", name=matching[0], to="done", comment=comment)
            print(reply)
            if "NOT added" in reply:
                print(f"Kept {branch}. Add this to the card by hand:\n\n{comment}")
                continue
            git("branch", "-D", branch)
            print(f"Deleted {branch}" + (" here and on origin" if remote else ""))


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "start":
        start(args[1])
    elif args == ["done"]:
        done()
    else:
        sys.exit(__doc__)
