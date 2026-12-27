---
name: review-pr
description: Review a pull request before it is merged into dev. This is the agent review for medium- and high-risk changes; also use it when the user asks to review a pull request of this project.
argument-hint: "[pull request number]"
---

# Review a pull request

The input is `$ARGUMENTS`: the pull request number. Judge the change from the diff and the code, not
from what its author says about it. Only read: the author makes the fixes and merges.

1. Read the diff with `gh pr diff <number>`, then `CLAUDE.md` and the code around each change,
   including the callers of what changed.
2. Look for what tests and linters miss:
   - wrong results, unhandled corner cases, errors that reach the user;
   - races and leaked connections, sessions or tasks;
   - PostgreSQL behaviour that the SQLite tests do not show;
   - Telegram calls in API requests outside `run_in_background`;
   - missing tests, migrations, UI strings or bot texts.
3. Check the risk rating against "Rate the risk" in [ship.md](../task/ship.md).
4. Report one verdict, then the findings, each with `file:line` and what goes wrong:
   - `pass`: nothing that should block the merge;
   - `changes needed`: the findings that block it;
   - `human review`: you cannot tell whether it is safe, or it should be rated `high` and is not.

   The user approves every `medium` and `high` change before it is merged, so a `high` rating is
   no reason for `human review` by itself.
