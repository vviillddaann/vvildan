#!/bin/sh
# Schedules the weekly security check on this machine, for one developer of the project.
# Run it from the main checkout once `dev` has this skill. Running it again is safe.
# To remove: systemctl --user disable --now vvildan-security.timer
set -eu

# The main checkout, also when this is run from a git worktree.
repo=$(dirname -- "$(git -C "$(dirname -- "$0")" rev-parse --path-format=absolute --git-common-dir)")
worktree=$repo-security
units=$HOME/.config/systemd/user

# `gh` takes the repository from the current directory.
cd "$repo"
git fetch origin
[ -d "$worktree" ] || git worktree add --detach "$worktree" origin/dev
gh label create security --description "Opened by the security check" --color b60205 --force

mkdir -p "$units"
cat >"$units/vvildan-security.service" <<EOF
[Unit]
Description=Security check of vvildan

[Service]
Type=oneshot
ExecStart=/bin/sh $worktree/.claude/skills/security/run.sh
EOF
cat >"$units/vvildan-security.timer" <<EOF
[Unit]
Description=Weekly security check of vvildan

[Timer]
OnCalendar=Mon 11:00
# A run missed while the machine was off starts when it is next on.
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now vvildan-security.timer
systemctl --user list-timers vvildan-security.timer
