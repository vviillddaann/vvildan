# Ship a task branch

Shared by the `fix` and `feature` skills and by `other` tasks.

1. Run the CI checks from `CLAUDE.md` ("Common commands"). Fix failures before going on. A test
   that passes only on a rerun has failed, here and in CI: find and fix the cause.
2. Rate the risk (below) and mark the card with `set_risk` on the `courier` MCP server.
3. Commit, push the branch and open a pull request into `dev` with
   `gh pr create --base dev --label "risk: <low|medium|high>"`. Say what changed, why, how it was
   tested and why it has that risk. The repository is public, so leave out card details and log
   contents.
4. Watch CI with `gh pr checks --watch`. Fix failures before going on. The `review` check is the
   agent review of a `high` change, handled in step 5.
5. Get the approvals that the risk calls for, on top of passing CI:
   - `low`: none. Merge once CI passes, without asking the user.
   - `medium`: agent review (below). Go on to the merge when it passes.
   - `high`: agent review (below), then the user's review. Give the user the link to the pull request
     and the agent's verdict and findings, ask them to review it, and whether to merge and, if step 7
     applies, deploy. Stop until they answer: they approve even a change that the agent passed. If
     they ask for changes, make them, push and repeat from step 4.
6. Merge with `gh pr merge --merge`, then `git switch dev && git pull --ff-only`. Then delete the
   merged branch:
   - `task/...`: the `post-merge` hook moves the card to `done` and deletes the branch. If it keeps
     the branch, fix the reason it gives and run `python3 .claude/task.py done`.
   - Any other, but never `dev` or `main`:
     `git fetch origin && git merge-base --is-ancestor origin/<branch> origin/dev && git branch -d <branch> && git push origin --delete <branch>`.
     If it stops because the branch has commits that are not in `dev`, tell the user.

   The merge starts the CI pipeline on `dev`: find the run with `gh run list --branch dev` and watch
   it with `gh run watch <id> --exit-status`. If it fails, tell the user and stop.
7. If the change touches only `.claude/`, `.github/`, `tests/` or documentation, the running app
   stays the same: skip to step 9. Otherwise deploy once the user agrees (ask now for `low` and
   `medium`, giving the agent review's findings if there was a review), as in `CLAUDE.md` ("Deploy
   to VPS"), starting from step 2, as the pull request has done step 1. First check
   `git log origin/main..origin/dev`, and tell the user if it holds other work that would ship too.
8. Verify: `docker compose ps` on the VPS shows every service up and `api` healthy,
   <https://labhealth.pro/webapp/> answers 200, and the logs since the deploy show no new errors
   (`sh .claude/skills/fix/logs.sh 10m`).
9. Report the pull request link, the risk, the agent review's findings if there was a review, what
   was done, what you verified and what you could not. What is left for the user to do gets a card,
   as in "When something needs the user" in [SKILL.md](SKILL.md).

## Rate the risk

Rate the whole diff (`git diff origin/dev`) by its riskiest part. When in doubt, take the higher
level.

| Risk | The diff |
| --- | --- |
| `high` | Touches sign-in, admin or who may see or change data; personal data or logging of it; database models, migrations, deleting or rewriting data, backups; settings and secrets; deploy (`compose.yaml`, Dockerfiles, Nginx, `fabfile.py`); how changes get checked and approved (`.github/`, `.claude/`, `CLAUDE.md`, pre-commit config); or removes or weakens tests |
| `medium` | Changes how the app behaves in any other way, or its dependencies |
| `low` | Leaves behaviour as it is: documentation, added tests, translations and UI wording, styling |

A risk that the user set on the card stands unless yours is higher. Rate again if later commits
change what the diff touches.

A task without a card has only the pull request label.

## Agent review

For `high`, GitHub Actions runs it (`.github/workflows/agent-review.yml`): the `risk: high` label
starts the `review` check, each push repeats it, and the verdict is a comment on the pull request.
The check fails on any verdict but `pass`. It always reviews on Opus. It leaves the details of a
security problem out: look into the file it names and tell the user in the chat. If it did not run, or failed without a verdict (no token,
for example), say so and run the review yourself, as for `medium`.

For `medium`, start a `general-purpose` agent with the `Agent` tool, on a different model from
yours (`opus`, or `sonnet` if you are Opus), with this prompt: "Follow
.claude/skills/review-pr/SKILL.md for pull request <number>." Add nothing about the change, so that
it judges with fresh eyes.

- `pass`: comment the verdict and findings on the pull request, unless CI already has, with details
  of security problems left for the chat, and go on with step 5.
- `changes needed`: fix the findings, push, watch CI and run one more review. If that one does not
  pass, treat the change as `high` and take the open findings to the user.
- `human review`: treat the change as `high` and take the reason and any open findings to the user.

When the risk goes up to `high`, update the card and the label (`gh pr edit`), and go on to the
user's review: the agent review has been done. The label also starts the CI review, so take its
verdict to the user too. The repository is public, so keep details of security problems out of pull
request comments and tell the user in the chat.
