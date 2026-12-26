---
name: feature
description: Build a new feature or change how something works, from the card to a verified deploy. Use when the task adds or changes behaviour, whether it comes as a card or as a description. For something broken use the fix skill.
argument-hint: "[card title or what to build]"
---

# Feature

The input is `$ARGUMENTS`: a card title or a description of the feature.

## 1. Card and branch

Take the card with the `task` skill (steps 1–4). If there is no card, offer one titled
`<Area> - <what>`; on yes, add it with `add_todo`, starting the body with the frontmatter
`type: feature` and an empty `risk:`, and take it. On no, create `feature/<short-name>`
from `origin/dev`.

## 2. Explore

Read the code the feature touches, find the closest existing feature to follow, and check the docs
with `list_docs` and `read_doc`.

## 3. Plan

Show a short plan and wait for the user's approval before changing code:

- What the user of the app will see, and what is out of scope.
- Files to change, including any migration, UI strings and bot texts.
- How it will be tested.
- Open questions.

## 4. Build

- Implement the approved plan, with tests for the new behaviour.
- After model changes, add an Alembic migration and check it against the compose database.
- After adding UI strings, run `npm run i18n:extract` and translate every locale.
- For UI changes, check the screen in the running app, or tell the user that you could not.

Anything you find that needs the user's action, or does not belong on this branch, goes on the
board, as in "When something needs the user" in the [task skill](../task/SKILL.md).

## 5. Ship

Follow [ship.md](../task/ship.md).
