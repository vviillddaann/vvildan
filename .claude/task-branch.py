#!/usr/bin/env python3
"""Switch to the git branch of a task note, creating it from origin/dev if needed.

Usage: python3 .claude/task-branch.py "12 Fix login.md"   ->   task/12-fix-login
"""

import re
import subprocess
import sys


def branch_name(note: str) -> str:
    title = re.sub(r"\.md$", "", note.strip(), flags=re.IGNORECASE).lower()
    slug = re.sub(r"[\W_]+", "-", title).strip("-")[:60].rstrip("-")
    if not slug:
        sys.exit(f"No letters or digits in the note name: {note!r}")
    return f"task/{slug}"


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], capture_output=True, text=True)
    if result.returncode:
        sys.exit(result.stderr.strip())
    return result.stdout.strip()


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    branch = branch_name(sys.argv[1])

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


if __name__ == "__main__":
    main()
