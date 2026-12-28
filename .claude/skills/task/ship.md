# Ship a task branch

Shared by the `fix` and `feature` skills and by `other` tasks.

Commit, push and open the pull request without asking. The risk level decides the rest:

- `low`: merge and deploy without asking, and send no link: say in one line what is deployed.
- `medium` and `high`: send only the link to the pull request,
  `https://github.com/<owner>/<repo>/pull/<number>`, not to the branch, and wait for the user's OK to
  merge.

The details belong in the pull request. At any level, add only:

- a question that needs the user's answer;
- what failed or could not be verified;
- the agent review's verdict and open findings when it did not pass;
- details of security problems that are kept out of the pull request, always before a merge or
  deploy;
- the titles of cards you created.

1. Run the CI checks from `CLAUDE.md` ("Common commands"). Fix failures before going on. A test
   that passes only on a rerun has failed, here and in CI: find and fix the cause.
2. Rate the risk (below) and mark the card with `set_risk` on the `courier` MCP server.
3. Commit, push the branch and open a pull request into `dev` with
   `gh pr create --base dev --label "risk: <low|medium|high>"`. Say what changed, why, how it was
   tested, what was not verified and why it has that risk. The repository is public, so leave out
   card details and log contents.
4. Watch CI with `gh pr checks --watch`. Fix failures before going on.
5. Get the approvals that the risk calls for, on top of passing CI:
   - `low`: none. Merge once CI passes, without asking the user.
   - `medium` and `high`: agent review (below), then the user's OK. Send the user the link, with any
     security details and, if the agent review did not pass, its verdict and open findings. Ask them
     to review, and whether to merge, which also deploys. Stop until they answer: they approve even a
     change that the agent passed. If they ask for changes, make them, push and repeat from step 4.
6. Merge with `gh pr merge --merge`, then update the checkout:
   - Main checkout: `git switch dev && git pull --ff-only`.
   - Git worktree, where `dev` cannot be checked out:
     `git fetch origin && git switch --detach origin/dev`.

   Then delete the merged branch:
   - `task/...`: in the main checkout the `post-merge` hook moves the card to `done` and deletes
     the branch. In a worktree, or if the hook keeps the branch, fix the reason it gives and run
     `python3 .claude/task.py done`.
   - Any other, but never `dev` or `main`:
     `git fetch origin && git merge-base --is-ancestor origin/<branch> origin/dev && git branch -d <branch> && git push origin --delete <branch>`.
     If it stops because the branch has commits that are not in `dev`, tell the user.

   In a worktree, then update the main checkout too, without asking. It is pulled only while it is
   on `dev`, as a fast-forward that refuses to overwrite uncommitted changes to tracked files. Hooks
   stay off: the card is already dealt with, and pre-commit would set uncommitted edits aside while
   its hook runs.

   ```sh
   main=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")
   [ "$(git -C "$main" branch --show-current)" = dev ] && git -C "$main" -c core.hooksPath=/dev/null pull --ff-only
   ```

   If it is on another branch or the pull fails, leave it as it is and say so.

   The merge starts the CI pipeline on `dev`: find the run with `gh run list --branch dev` and watch
   it with `gh run watch <id> --exit-status`. If it fails, tell the user and stop.
7. Deploy without asking, whatever the change touches: the VPS runs `dev`. Deploy the commit whose
   CI run just passed, so that a newer merge still in CI does not ship with it:
   `uv run fab deploy-dev --commit=<sha>`, with the sha from `gh run view <id> --json headSha`.
   It prints `Go back to: <old sha>`, the last commit that came up on the VPS.

   "Refused: the server has a newer commit" means that the VPS checkout is ahead of `<sha>`. Read
   what came up there with `ssh hostkey 'cat /home/bikmetle/vvildan/.git/deployed'`. If that commit
   has this one in it (`git fetch origin && git merge-base --is-ancestor <sha> <deployed sha>`), a
   later merge is deployed: go on to step 8. If it does not, the later commit never came up. A
   refused deploy names no commit to go back to, so then, or if a check fails, leave the VPS as it is
   and tell the user.
8. Verify: `docker compose ps` on the VPS shows every service up and `api` healthy,
   <https://labhealth.pro/webapp/> answers 200, and the logs since the deploy show no new errors
   (`sh .claude/skills/fix/logs.sh --running 10m`, which leaves out the removed containers).

   If the deploy or a check fails, tell the user at once and read the logs
   (`sh .claude/skills/fix/logs.sh 10m`). Then:
   - The connection dropped: the VPS may still be deploying, or may have stopped in the build with
     the old containers running, which pass the checks. Wait for it, then read what came up:
     `ssh hostkey 'cd /home/bikmetle/vvildan && flock .git/deploy.lock cat .git/deployed'`. Only if it
     is `<sha>` did the deploy finish: run the checks above. If it is not and the old containers still
     run, deploy again; if they do not, it failed later.
   - It failed before `docker compose down` (connection, fetch or build): the old containers are
     still running. Run the checks above to confirm it.
   - It failed later, and `git log --full-history --oneline <old sha>..<sha> -- alembic/versions` is
     empty:
     `uv run fab deploy-dev --commit=<old sha> --back --replacing=<sha>`, then run the checks again.
     If it is refused because the server is no longer on `<sha>`, another session has deployed since:
     leave the VPS as it is and tell the user.
   - It failed later and that lists a commit: the older code may not start on the newer database.
     Leave the VPS as it is and ask the user how to go on.

   `dev` still holds the commit that failed: fix or revert it there before anything else is deployed.
9. Add to the pull request anything that its description does not say yet about what you verified
   and could not, leaving out log contents and security details, then report as the risk level says
   above. What is left for the user to do gets a card, as in "When something needs the user" in
   [SKILL.md](SKILL.md).

## Rate the risk

Rate the whole diff (`git diff origin/dev`) by its riskiest part. When in doubt, take the higher
level.

| Risk | The diff |
| --- | --- |
| `high` | Touches sign-in, admin or who may see or change data; personal data or logging of it; database models, migrations, deleting or rewriting data, backups; settings and secrets; deploy (`compose.yaml`, Dockerfiles, Nginx, `fabfile.py`); how changes get checked and approved (`.github/`, `.claude/`, `CLAUDE.md`, pre-commit config, `scripts/security_accepted.txt`); what agents read from dependencies (`.agents/`, or a version change of a package whose skill is linked there, such as FastAPI); or removes or weakens tests |
| `medium` | Changes how the app behaves in any other way, or its dependencies |
| `low` | Leaves behaviour as it is: documentation, added tests, translations and UI wording, styling |

A risk that the user set on the card stands unless yours is higher. Rate again if later commits
change what the diff touches.

A task without a card has only the pull request label.

## Agent review

Start a `general-purpose` agent with the `Agent` tool, with `model: "opus"` and `effort: "high"`,
and with this prompt: "Follow .claude/skills/review-pr/SKILL.md for pull request <number>." Add
nothing about the change, so that it judges with fresh eyes.

Whatever the verdict, comment it and the findings on the pull request, with details of security
problems left for the chat.

- `pass`: go on with step 5.
- `changes needed`: fix the findings, push, watch CI and run one more review. If that one does not
  pass, treat the change as `high` and take the open findings to the user.
- `human review`: treat the change as `high` and take the reason and any open findings to the user.

When the risk goes up to `high`, update the card and the label (`gh pr edit`), and go on to the
user's review: the agent review has been done. The repository is public, so keep details of security
problems out of pull request comments and tell the user in the chat.
