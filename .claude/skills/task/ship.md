# Ship a task branch

Shared by the `fix` and `feature` skills and by `other` tasks.

1. Run the CI checks from `CLAUDE.md` ("Common commands"). Fix failures before going on.
2. Commit, push the branch and open a pull request into `dev` with `gh pr create --base dev`. Say
   what changed, why and how it was tested. The repository is public, so leave out card details and
   log contents.
3. Watch CI with `gh pr checks --watch`. Give the user the link and ask whether to merge and, if
   step 5 applies, deploy. Stop until they answer.
4. Merge with `gh pr merge --merge`, then `git switch dev && git pull --ff-only`. The `post-merge`
   hook moves the card to `done` and deletes the branch.
5. If the change touches only `.claude/`, `.github/`, `tests/` or documentation, the running app
   stays the same: skip to step 7. Otherwise deploy as in `CLAUDE.md` ("Deploy to VPS"), starting
   from step 2, as the pull request has done step 1. First check `git log origin/main..origin/dev`,
   and tell the user if it holds other work that would ship too.
6. Verify: `docker compose ps` on the VPS shows every service up and `api` healthy,
   <https://labhealth.pro/webapp/> answers 200, and the logs since the deploy show no new errors
   (`sh .claude/skills/fix/logs.sh 10m`).
7. Report what was done, what you verified and what you could not. What is left for the user to do
   gets a card, as in "When something needs the user" in [SKILL.md](SKILL.md).
