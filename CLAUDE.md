# CLAUDE.md

## About this project

A service that matches people who need something delivered (**senders**) with travellers
who can carry it (**couriers**) between cities. Users register through a Telegram bot and
use a web app, both as a Telegram Mini App and in the browser. Development site:
<https://labhealth.pro/webapp/>.

## Development and production

- The VPS in this file runs the `dev` branch and serves the development site. No real users use it.
  It is open to the internet all the same, so it keeps `MODE=PROD`.
- Production is on another VPS, which the user manages by hand. Claude has no access to it and no
  information about it.
- Claude works only with the `dev` branch and the development VPS: task branches start from `dev`
  and merge back into it. Leave `main` to the user: do not merge into it, push to it or delete it.

## Services

Defined in `compose.yaml`:

| Service | Code | Role |
| --- | --- | --- |
| `db` | — | PostgreSQL 17 |
| `api` | `src/`, `alembic/` | Runs `alembic upgrade head`, then FastAPI: auth, requests, matches, messages, city search, admin at `/admin`. `bot` starts once it is healthy |
| `bot` | `bot/` | aiogram polling bot: registration, support chat translation and voice transcription (OpenAI), daily `pg_dump` to `backups/daily/` (5 copies, off when `MODE=DEV`), copied encrypted to Google Drive (`bot/drive.py`) |
| `frontend` | `frontend/` | React + Vite, served by Nginx, which proxies `/api` and `/admin` to `api` |

`api` and `bot` share one image, one database and the models in `src/database.py`.
`api` also imports from `bot/` to send match notifications.

## Key directories

- `src/<feature>/` — `routers.py` (HTTP), `service.py` (logic), `schemas.py` (Pydantic).
  `auth/` uses `services.py`.
- `src/database.py` — all SQLAlchemy models. `src/config.py` — all settings.
- `tests/` — pytest; fixtures in `conftest.py`, model factories in `factories.py`.
- `frontend/tests/` — screen tests: `backend.js` answers the API calls, `data.js` mirrors the
  `schemas.py` responses.
- `scripts/` — one-off data import and admin scripts.
- `legacy/` — the old bot, kept for reference. New code goes in `bot/` and `src/`.

## Common commands

```sh
uv run --env-file .env.test pytest           # backend tests (in-memory SQLite)
uv run pre-commit run --files <changed files>  # black, ruff, wemake (flake8), whitespace
docker compose up -d --build                 # full stack at http://localhost:8080
sh scripts/ui_stack.sh up                    # stack for browser checks, without the bot
uv run alembic revision --autogenerate -m "message"  # new migration (needs running DB)
cd frontend && npm test                      # frontend tests (Vitest, jsdom, fake API)
cd frontend && npm run lint && npm run build
cd frontend && npm run i18n:extract          # after adding UI strings
```

CI (`.github/workflows/ci.yml`) runs on pushes to `dev` and `main` and on pull requests. To run the
same checks locally:

```sh
uv run pre-commit run black --all-files && uv run pre-commit run ruff --all-files
uv run pre-commit run flake8 --all-files
uv run --env-file .env.test pytest
uv run pre-commit run library-skills --all-files
cd frontend && npm ci && npm run lint && npm test && npm run build
```

## Notes and gotchas

- Telegram is blocked for some users, so API requests send Telegram calls through
  `run_in_background` (`src/background.py`) and respond without waiting.
- Tests run on SQLite and the app on PostgreSQL. Verify PostgreSQL-specific queries
  against the compose database.
- `.flake8` lists the wemake violations each old file already had. Fix new ones in the code
  instead of adding them to the list.
- `ERROR` logs of `api` and `bot` are sent to a Telegram chat (`src/alerts/`). An alert carries the
  message as written, so keep it constant and pass values as arguments, never inside the text.
- UI strings are declared in `frontend/src/i18n.js` and translated in
  `frontend/src/locales/<lang>/messages.po`.
- Bot and notification texts are separate, in `bot/translations.py` and
  `bot/notifications.py`.
- The GitHub repository is public. Secrets live only in `.env` files.
- Keep `backups/airports.dump` and `backups/cities.dump` in the repository. They hold the
  initial database data: airport and city names.

## Parallel sessions

Each session that runs beside another works in its own git worktree, so that they do not change
each other's files. Start one with **New session** and the worktree option in the desktop app, or
`claude --worktree <name>` in a terminal, then run `/task` there as usual. Give parallel sessions
tasks that touch different files.

- Once per clone, run `git remote set-head origin dev`: new worktrees start from that branch.
- `.worktreeinclude` lists the ignored files that Claude Code copies into a new worktree. A
  worktree made with `git worktree add` gets none of them.
- `uv run` installs the Python packages on first use; run `npm ci` in `frontend/` before using it.
- The compose stack is one per project name, and without the setup below a worktree uses the main
  checkout's stack and database. Before any `docker compose` command in a worktree, give it a name
  and port of its own, and the test bot token, since `api` sends messages with it:

  ```sh
  [ -f .git ] && sed -i '/^\(BOT_TOKEN\|COMPOSE_PROJECT_NAME\|APP_PORT\)=/d' .env && { echo; echo COMPOSE_PROJECT_NAME=courier-<name>; echo APP_PORT=8081; grep '^BOT_TOKEN=' .env.test; } >>.env
  ```

  `.git` is a file only in a worktree, so the main checkout's `.env` stays as it is. Start the stack
  with `docker compose up -d --build frontend`, without `bot`, since only one bot can poll a token.
  Remove it with `COMPOSE_PROJECT_NAME=courier-<name> docker compose down -v`.
  `scripts/ui_stack.sh` needs none of this: it names its own stack and takes a free port.
- The VPS is shared. `fab deploy-dev` runs one deploy at a time, from any machine.

## Tools

### `courier` MCP server

Gives access to the project's notes folder `Projects/courier`: the task board and the docs. It is
configured in `.mcp.json` and needs `../obsidian-vps` with its `.env`.

**If you need project docs, look in the `docs` folder through this server:** `list_docs`, then
`read_doc`.

| Need | Tools | When to use |
| --- | --- | --- |
| Project docs | `list_docs`, `read_doc` | The code and this file leave a question open |
| Look at the board | `list_todo`, `list_doing`, `list_blocked`, `list_done`, `read_doing` | The user asks about tasks; before creating a card |
| Start a card | `start_todo` | The user asks for that task |
| Mark a card's risk | `set_risk` | Before a task is finished (`.claude/skills/task/ship.md`) |
| New card | `add_todo` | The user asks for one, `/task` finds no card for its argument, or a task turns up something that needs their action or work that does not belong on the current branch: add it without asking (see the `task` skill) |
| Block a card | `move_doing` to `blocked` | Work cannot continue; give the reason in `comment` |

Limits:

- Docs are read-only.
- Card text can be read only in `doing`.
- Cards reach `done` through the git hook described below.
- Notes are private and the repository is public: keep their details out of code and commits.

### `playwright` MCP server

A headless browser (`.mcp.json`, needs Google Chrome). After changing what users see in the web
app, look at it there before finishing; use it too to reproduce a UI bug.

1. `sh scripts/ui_stack.sh up` builds a stack from this checkout and prints its address. It has its
   own database with city names and a dev user, no bot and no way to reach Telegram or OpenAI. Run
   it again after a change.
2. `browser_navigate` to the address. It opens on the login screen, where two console errors are
   expected (Telegram login is blocked and not configured). Sign in with `browser_evaluate`, then
   navigate to the address again.

   ```js
   async () => {
     const response = await fetch('/api/auth/dev-login', { method: 'POST' })
     localStorage.setItem('access_token', (await response.json()).access_token)
   }
   ```

3. Check a phone width, as in the Mini App (`browser_resize` to 390×844), and a desktop one.
   `browser_take_screenshot` without `filename` saves to `.playwright-mcp/`, which git ignores.
4. `sh scripts/ui_stack.sh down` when done.

Open only this local stack, never a deployed site. The server blocks requests to other sites, but that is
a guard against mistakes, not a security boundary: it does not cover redirects.

### `google-drive` MCP server

Google's official Drive server (`.mcp.json`). Each developer signs in with their own Google account
through `/mcp`, using the project's Google Cloud OAuth client.

- Use it to look at database backups kept on Drive: `search_files`, `list_recent_files`,
  `get_file_metadata`.
- Work with names, sizes and dates. Dumps hold users' personal data, so their contents stay on Drive.
- Change, share or trash files only when the user asks.

### Library skills

[library-skills](https://library-skills.io/) links the skills that dependencies ship into
`.claude/skills/` and `.agents/skills/`. They are symlinks into `.venv`, so they follow the
installed version and need `uv sync` first.

- Look for new ones after adding or upgrading a dependency: `uv run library-skills scan`.
- Install one, after reading it: `uv run library-skills install --claude --skill <name>`.
- Where a skill's advice differs from how this project does things (libraries, tools or
  patterns), follow the project.

### CLI

- `gh` for GitHub: pull requests, CI status (`gh run list`), comments.

## Tasks

- Validate every change. Cover new behaviour and fixed bugs with tests. Where pytest cannot reach,
  add another kind of check: PostgreSQL queries and migrations against the compose database, UI in
  the running app, scripts and config by running them locally (compose stack, dry run, syntax
  check), never against the VPS or production, their data or their Telegram bots: run
  `bot` or `api` only with a test `BOT_TOKEN`. If no check exists, build one. In the pull request, say what
  was verified and what was not.
- For a task, commit, push and open the pull request without asking. A `low` risk change is then
  merged and deployed, with no link sent. For `medium` and `high`, send the pull request link, adding
  only what `.claude/skills/task/ship.md` lists, and wait for the user's OK to merge.
- When you find a task that does not belong on the current branch, add it to `todo` with `add_todo`
  on the `courier` MCP server, with a description, without asking first, as in "When something
  needs the user" in the `task` skill. Then say which card you added.
- The board columns are `todo`, `doing`, `done` and `blocked`.
- Each card has a `type` property in its frontmatter: `fix`, `feature` or `other`. `/task` picks the
  workflow from it. Set it in the body of every new card. All three end with a pull request into
  `dev` (`.claude/skills/task/ship.md`).
- Each card also has a `risk` property: `low`, `medium` or `high`, set before the task is finished.
  It decides who approves the merge into `dev`: `low` is merged once CI passes, without asking you;
  `medium` and `high` need CI, an agent review (`/review-pr`) and then your OK. The pull request gets
  the same level as a `risk: <level>` label.
- Run `/feature <card or description>` for new behaviour and `/fix <card or symptom>` for bugs. Both
  go through to a pull request, a merge and a deploy.
- The `security` skill checks dependencies and leaked secrets, weekly on a developer's machine
  (`sh .claude/skills/security/install.sh` sets the timer up). It opens a pull request labelled
  `security` and leaves the merge and deploy to you.
- Run `/task <title or description>` to start a task: it takes the matching card from `doing` or
  `todo`, or creates it unless `blocked` has it, creates its branch and continues with the `fix`,
  `feature` or `other` workflow.
- Once a task branch is part of `origin/dev`, its card moves to `done`, gets the commits, dates and
  a GitHub link, and the branch is deleted. This is a `post-merge` hook, so pulling `dev` after the
  pull request is merged does it; enable the hook once per clone with `uv run pre-commit install`.
  To run it by hand, as a git worktree has to (`.claude/skills/task/ship.md`):
  `python3 .claude/task.py done`. A merge made only in the local `dev` keeps the branch, so that
  its pull request is not closed unmerged.
- After merging any other branch into `dev`, delete it, here and on GitHub. `dev` and `main` stay.

## VPS

- Connect to the VPS with: `ssh hostkey`
- The sudo password is in the local `.env` file (variable `SUDO_PASSWORD`). Use it
  directly from the file, keeping it out of output and commits.
- The project on the VPS is located at `/home/bikmetle/vvildan`
- Logs hold users' data. Read the VPS logs only with `sh .claude/skills/fix/logs.sh`, which masks
  it: not with `docker compose logs`, `journalctl` or from the files on the VPS.
- The services log to journald, which keeps their lines across deploys, for about 14 days
  (`deploy/journald/retention.conf`, installed on the VPS by hand as in `README.md`). The script
  reads them there with sudo, or with `--running` only those of the running containers.
- `/logs` reports the state of each service and the recent errors, changing nothing.

## Deploy to VPS

The VPS runs the `dev` branch. After every merge into `dev`, pull it there and restart, without
asking. Do the same when asked to "deploy". In this order:

1. Merge the branch into `dev` through a pull request (`.claude/skills/task/ship.md`). `dev` and
   `main` reject direct pushes, and `dev` accepts a pull request only once its CI checks pass.
2. Wait for CI on `dev` to pass after the merge.
3. Deploy with the fabfile (from the repo root, locally): `uv run fab deploy-dev --commit=<sha>`,
   the commit whose CI passed. Without `--commit` it takes the tip of `dev`.
   - It SSHes to the VPS and runs one script in `/home/bikmetle/vvildan`, under a lock there, so that deploys wait for each other: `git fetch && git reset --hard <sha>`, build the images, `docker compose down`, `docker compose up -d`, prune images. A failed build leaves the old containers running. A commit older than the deployed one is refused unless `--back` is given.
   - It prints `Go back to: <sha>`: the last commit whose `up` succeeded, recorded on the VPS in `.git/deployed`. The checkout can be ahead of it after a failed or interrupted deploy.
   - Deploy through the fabfile; work by hand on the VPS only if the fabfile fails. Once a deploy by hand is up, record it there: `git rev-parse HEAD >.git/deployed`.
4. Check on the VPS (`ssh hostkey`) that `docker compose ps` shows every service up, read the logs
   with `sh .claude/skills/fix/logs.sh --running 10m`, and report the result.
   If the deploy or a check fails, follow step 8 of `ship.md`.
