#!/bin/sh
# The weekly security check that install.sh schedules. It works only in its own git worktree.
#   run.sh             scan, and have Claude Code open a pull request for what is open
#   run.sh --dry-run   scan and judge only: no card, branch or pull request
# SECURITY_REF picks the commit to check (default origin/dev), CLAUDE_BIN the Claude Code binary.
set -eu

notify() {
    notify-send "vvildan security check" "$1" 2>/dev/null || true
}

say() {
    echo "$1"
    notify "$1"
}

find_claude() {
    command -v claude && return
    # Without the CLI, use the one that comes with the VS Code extension.
    ls -d "$HOME"/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude |
        sort -V | tail -n 1
}

# A function, so that the shell has read the whole script before the checkout replaces it.
main() {
    dry_run=
    [ "${1:-}" = --dry-run ] && dry_run=dry-run

    cd "$(dirname -- "$0")/../../.."
    # In a linked worktree .git is a file. The main checkout is left to its owner.
    [ -f .git ] || { echo "Run install.sh first: this is not the check's own worktree." >&2; exit 1; }

    if [ -z "${SECURITY_UPDATED:-}" ]; then
        # A missed run starts as soon as the machine is on, often before the network is.
        tries=0
        until git fetch --quiet --prune origin; do
            tries=$((tries + 1))
            [ "$tries" -lt 30 ] || return 1
            sleep 20
        done
        # A half-done merge would block the switch below, and every run after this one.
        git merge --abort 2>/dev/null || true
        # What an interrupted run left goes on a branch of its own: a stash would be shared with
        # the main checkout.
        if [ -n "$(git status --porcelain)" ]; then
            git switch --quiet -c "security-leftovers/$(date +%Y%m%d-%H%M%S)"
            git add --all
            git commit --quiet --no-verify -m "Leftovers of an interrupted security check"
        fi
        git switch --quiet --detach "${SECURITY_REF:-origin/dev}"
        # Start over, so that the run uses this script as it is in that commit.
        SECURITY_UPDATED=1 exec /bin/sh .claude/skills/security/run.sh "$@"
    fi

    if [ -z "$dry_run" ]; then
        open=$(gh pr list --state open --label security --json url --jq '.[].url')
        if [ -n "$open" ]; then
            say "Waiting for you to merge or close $open"
            return
        fi
    fi

    findings=$(python3 .claude/skills/security/scan.py)
    if [ "$findings" = "[]" ]; then
        echo "Nothing is open."
        return
    fi

    claude=${CLAUDE_BIN:-$(find_claude)}
    out=$(mktemp)

    # Only what the skill needs. This is a guard against mistakes, not a sandbox: the tests and
    # package scripts that it runs are code, with this user's access.
    set -- Skill Glob Grep mcp__courier__list_todo mcp__courier__list_doing \
        mcp__courier__list_blocked mcp__courier__list_done \
        "Bash(python3 .claude/skills/security/scan.py)" \
        "Bash(python3 .claude/skills/security/scan.py *)" "Bash(git status *)" "Bash(git log *)"
    if [ -z "$dry_run" ]; then
        set -- "$@" Agent mcp__courier "Edit(./**)" \
            "Bash(python3 .claude/task.py start *)" \
            "Bash(git diff *)" "Bash(git show *)" "Bash(git add *)" "Bash(git commit *)" \
            "Bash(git fetch *)" "Bash(git merge origin/dev)" "Bash(git push -u origin HEAD)" \
            "Bash(gh pr create *)" "Bash(gh pr list *)" "Bash(gh pr view *)" \
            "Bash(gh pr diff *)" "Bash(gh pr comment *)" "Bash(gh pr checks *)" \
            "Bash(gh pr edit *)" "Bash(gh run view *)" \
            "Bash(uv lock *)" "Bash(uv sync *)" "Bash(uv export *)" \
            "Bash(uv run --env-file .env.test pytest *)" "Bash(uv run pre-commit run *)" \
            "Bash(npm ci *)" "Bash(npm install *)" "Bash(npm update *)" "Bash(npm audit *)" \
            "Bash(npm ls *)" "Bash(npm view *)" "Bash(npm run lint)" "Bash(npm run build)" "Bash(npm test)"
    fi

    status=0
    timeout 1h "$claude" -p "/security $dry_run" \
        --model opus \
        --permission-mode dontAsk \
        --setting-sources project \
        --strict-mcp-config \
        --mcp-config '{"mcpServers":{"courier":{"command":"sh","args":[".claude/courier-mcp.sh"]}}}' \
        --allowedTools "$@" \
        --disallowedTools "Bash(ssh *)" "Bash(scp *)" "Bash(sudo *)" "Bash(fab *)" \
        "Bash(uv run fab *)" "Bash(gh pr merge *)" \
        </dev/null >"$out" || status=$?

    cat "$out"
    summary=$(grep . "$out" | tail -n 1)
    rm -f "$out"
    # So that the task branch can be deleted once it is merged.
    git merge --abort 2>/dev/null || true
    git switch --quiet --detach
    if [ "$status" -ne 0 ]; then
        say "Failed (exit $status). See: journalctl --user -u vvildan-security"
        trap - EXIT
        exit "$status"
    fi
    notify "${summary:-Done}"
}

trap 'code=$?; [ "$code" -eq 0 ] || say "Stopped with an error (exit $code)"' EXIT
main "$@"
exit 0
