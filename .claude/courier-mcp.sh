#!/bin/sh
# Starts the task board MCP server from the obsidian-vps repo with its folder-scoped login.
# The credentials stay in that repo's .env; nothing secret is stored here.
set -eu

NOTES_REPO=${NOTES_REPO:-$(dirname -- "$0")/../../obsidian-vps}

env_value() {
    sed -n "s/^$1=//p" "$NOTES_REPO/.env" | head -n 1 | sed "s/^\([\"']\)\(.*\)\1$/\2/"
}

NOTES_WEB_USER=$(env_value COURIER_MCP_USER)
NOTES_WEB_PASSWORD=$(env_value COURIER_MCP_PASSWORD)
export NOTES_WEB_USER NOTES_WEB_PASSWORD

exec node "$NOTES_REPO/mcp/courier-mcp.mjs"
