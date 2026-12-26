#!/bin/sh
# Starts the task board MCP server from the obsidian-vps repo with its folder-scoped login.
# The credentials stay in that repo's .env; nothing secret is stored here.
set -eu

if [ -z "${NOTES_REPO:-}" ]; then
    # `obsidian-vps` sits next to the main checkout, which is not next to every git worktree.
    # A git hook sets GIT_DIR, which would be read relative to the wrong folder.
    unset GIT_DIR GIT_COMMON_DIR GIT_WORK_TREE
    git_dir=$(git -C "$(dirname -- "$0")" rev-parse --path-format=absolute --git-common-dir)
    NOTES_REPO=$git_dir/../../obsidian-vps
fi

env_value() {
    sed -n "s/^$1=//p" "$NOTES_REPO/.env" | head -n 1 | sed "s/^\([\"']\)\(.*\)\1$/\2/"
}

NOTES_WEB_USER=$(env_value COURIER_MCP_USER)
NOTES_WEB_PASSWORD=$(env_value COURIER_MCP_PASSWORD)
export NOTES_WEB_USER NOTES_WEB_PASSWORD

exec node "$NOTES_REPO/mcp/courier-mcp.mjs"
