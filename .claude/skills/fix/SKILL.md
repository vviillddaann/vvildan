---
name: fix
description: Fix a bug or an incident on the development VPS, from diagnosis to a verified deploy. Use when something that should already work is broken, such as an error, a crash, wrong behaviour or an outage, whether it comes as a card or as a description. For new behaviour use the feature skill.
argument-hint: "[card title or what is broken]"
---

# Fix

The input is `$ARGUMENTS`: a card title or a description of what is broken.

## 1. Understand the report

- If it names a card, take it with the `task` skill (steps 1–4).
- Write down the symptom: what happens, what should happen, who is affected and since when.
  Ask only for what you cannot find yourself.

## 2. Collect evidence

The logs and services here are the development VPS's. For a bug seen in production, ask the user
for the evidence: nothing on the VPS shows what happened there.

- VPS logs: `sh .claude/skills/fix/logs.sh [since] [regex]` shows the VPS Nginx logs and the
  container logs of every service. Read logs through this script, which masks secrets, contacts and users' data.
  The journal keeps them across deploys. With `--running` it reads only the running containers.
- Recent changes: `git log origin/dev` (the VPS runs `dev`), especially around when the symptom started.
- Known failure cases: `list_docs`, then `read_doc`, and `git log --grep` for similar fixes.

## 3. Find the cause

- Reproduce the bug with a failing test in `tests/`. For a bug that tests cannot reach, such as in
  the frontend or in PostgreSQL-specific code, reproduce it on the compose stack.
- State the cause and the evidence for it: a log line, a failing test or the code path. If you
  only have a hypothesis, say so and ask the user before changing code.

## 4. Card and branch

Look for an existing card with the [task skill](../task/SKILL.md) (steps 1–4), which checks
`blocked` and `done` too, and takes the card it finds. If there is none, offer one titled
`Fix - <symptom>` with the cause in the body, which starts with the frontmatter `type: fix` and an
empty `risk:`. On yes, add it with `add_todo` and take it with the `task` skill. On no, create
`fix/<short-name>` from `origin/dev`.

## 5. Fix

- Make the smallest change that removes the cause. Put other problems you notice on the board, as
  in "When something needs the user" in the [task skill](../task/SKILL.md), instead of fixing them
  here.
- The test from step 3 now passes.

## 6. Ship

Follow [ship.md](../task/ship.md). After the deploy, also confirm that the original symptom is gone:
repeat the reproducing action or run the log script with `--running` for the time since the deploy.
