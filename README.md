# Docker

Copy the environment template and fill in the Telegram and secret values:

```sh
cp .env.example .env
docker compose up --build
```

The web app is available at <http://localhost:8080>. Compose starts PostgreSQL,
runs Alembic migrations, and then starts the API, Telegram bot, and frontend.
Change `APP_PORT` in `.env` to expose a different host port.

Useful commands:

```sh
docker compose logs -f
docker compose down
docker compose down --volumes  # also deletes the local PostgreSQL data
```

## Database backups

With `MODE=PROD` (backups are off with `MODE=DEV`), the bot dumps the database once per UTC day to
`backups/daily/YYYY-MM-DD.dump` and keeps the 5 newest copies. Deploys and restarts
don't add extra copies. To see what it did on your own machine:

```sh
docker compose logs bot | grep -i backup
ls -l backups/daily
```

On the VPS, read the bot's log from your computer with the script that masks users' data:

```sh
sh .claude/skills/fix/logs.sh 24h backup
```

### Copies on Google Drive

The bot can also keep the 5 newest dumps in the `vvildan-backups` folder on Google Drive,
encrypted with [age](https://github.com/FiloSottile/age). The server holds only the public key.

1. Create a key pair on your own computer, outside the repository:
   `age-keygen -o ~/vvildan-backup.key`. It prints the public key. Keep a copy of the file
   somewhere safe: the backups can't be decrypted without it.
2. In Google Cloud, enable the Drive API and create a Web application OAuth client with the
   redirect URI `http://localhost:8765/callback`. Publish the app: in "Testing" status the
   refresh token expires after 7 days.
3. Put `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `.env`, then run
   `uv run python scripts/google_drive_auth.py` to get `GOOGLE_REFRESH_TOKEN`.
4. On the production server, set those three variables and `BACKUP_AGE_RECIPIENT`
   (the public key) in `.env`, and run `docker compose up -d --build bot`.

To restore, download a file from the folder and decrypt it:

```sh
age --decrypt -i ~/vvildan-backup.key -o backups/drive.dump 2026-12-24.dump.age
./scripts/restore_backup.sh backups/drive.dump
```

## Database restore

Start PostgreSQL, then run the restore helper. It asks for confirmation before
replacing existing database objects:

```sh
docker compose up -d db
./scripts/restore_backup.sh
```

You can also provide a different custom-format dump:

```sh
./scripts/restore_backup.sh backups/another.dump
```

A daily backup is restored the same way, for example
`./scripts/restore_backup.sh backups/daily/2026-12-24.dump`.


## Monitoring

### Error alerts

`api` and `bot` send their `ERROR` logs to a Telegram chat. To turn this on:

1. Create a private chat or group for alerts and add the bot to it. Send `/id` there to get the
   chat ID.
2. Set `ALERT_CHAT_ID` in `.env` and restart with `docker compose up -d`.
3. Send a test alert:

```sh
docker compose exec api python -m src.alerts
```

An alert names the service, the line that logged the error, the message without its values and the
exception types. It leaves out values and exception messages, which can hold users' data, so read
the logs for the details. The same error is sent at most once in 30 minutes, and at most 10 alerts
an hour are sent by each service; the next alert says how many were held back. An alert that did not
reach Telegram is sent again after a minute, if its error comes back.

A service that cannot start at all, or a server that is down, sends nothing. The uptime check covers
`api`, Nginx and the server, but not the bot: nothing reports a bot that hangs, is killed or fails
before its alerts are turned on.

### Uptime check

The check has to run outside the VPS, so it is set up in an external monitoring service, such as
UptimeRobot or Better Stack:

- Monitor `https://labhealth.pro/health` over HTTP every 5 minutes, expecting status 200. It answers
  502 while `api` is down.
- Have the service notify you where you will see it.
- To test it, run `docker compose stop api` on the server, wait for the notification, then run
  `docker compose start api`.

A deploy takes the services down for a moment, so a check at that moment can report it.

## Migrations

Create a migration:

```sh
alembic revision --autogenerate -m "YOUR_COMMENT_HERE"
```

Run migrations:

```sh
alembic upgrade head
```

## Admin

Apply the migrations before creating the first superuser:

```sh
alembic upgrade head
python scripts/create_superuser.py
```

The script asks for the Telegram ID (`tg_id`) of an existing user, then a username,
password, and password confirmation. It promotes that user to superuser; no new
user is created. Telegram IDs are unique. Password input is hidden. With Docker Compose running, use the API container instead:

```sh
docker compose exec api python scripts/create_superuser.py
```

Then open <http://localhost:8080/admin> and sign in with those credentials.
If `APP_PORT` is configured in `.env`, replace `8080` with that port.



```sh
PGPASSWORD='postgres' psql -U postgres -d courier -h localhost
```


restore db
./scripts/restore_backup.sh backups/cities.dump


### Telegram authentication

- Set the bot's Mini App/webapp button URL to `https://labhealth.pro/webapp/`
  (no trailing dot). It must be a Telegram Web App button, not a plain URL button.
  The Mini App SDK loads before React and supplies `initData`; the API verifies
  its signature and age, then logs the user in automatically without a login button.
- Set `WEBAPP_URL=https://labhealth.pro/webapp/` in the backend environment. Match
  notification buttons use this value and add `?tab=matches` automatically.
- Browser visitors to `https://labhealth.pro/` see **Log in with Telegram**.
  Browser visits to `/webapp/` use the same login screen.
  The current [Telegram Login SDK](https://core.telegram.org/bots/telegram-login)
  opens a popup and returns an ID token. The API verifies Telegram's RS256 signature,
  issuer, audience, expiry, issue time and the session-bound nonce before using the
  profile `id` to find the registered bot user. An OIDC `sub` is not a Bot API user ID.
- Users must first register through the bot, regardless of the login entry point.

In BotFather, select your bot, open **Login Widget**, add `https://labhealth.pro`
to **Allowed URLs**, and copy its **Client ID** to `TELEGRAM_LOGIN_CLIENT_ID` in `.env`.
Keep the default **RS256** signing algorithm. This popup SDK flow does not need a
Client Secret or a redirect callback URL. The previous legacy widget `/setdomain`
setup alone is not the configuration for this flow.

Rebuild the API and frontend together: `docker compose up -d --build api frontend`.
The production frontend is built with `/webapp/` as its public asset base.
The frontend Nginx supports both preserved and stripped `/webapp/` proxy prefixes,
and serves the app at `/` as well. The public reverse proxy must route the homepage
to this frontend instead of the default Nginx welcome page. See
[`deploy/nginx/labhealth-locations.conf`](deploy/nginx/labhealth-locations.conf) for
the location blocks to install in your existing HTTPS server configuration. Without the
`/api/support` block, attachments over 1 MB are refused.
Do not use `Cross-Origin-Opener-Policy: same-origin`; Telegram's popup needs
`same-origin-allow-popups` or no COOP header.
