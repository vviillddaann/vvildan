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

## Server logs

The services log to the systemd journal, which keeps their lines after `docker compose down`:
`journalctl CONTAINER_NAME=courier-api-1` reads them, with `sudo` if it shows nothing. On a host
without systemd, such as Docker Desktop, set `LOG_DRIVER=json-file` in `.env`.

Logs hold users' data, so a server keeps them for about 14 days
([`deploy/journald/retention.conf`](deploy/journald/retention.conf)). A deploy does not install
this setting: do it once on each server, from the project folder. It applies to the server's whole
journal, and entries past the limit are deleted for good.

```sh
sudo install -D -m 644 deploy/journald/retention.conf /etc/systemd/journald.conf.d/courier-retention.conf
sudo systemctl restart systemd-journald
```

Also check on the server that:

- `/var/log/journal` exists. Without it the journal is in memory, and a reboot empties it.
- `systemctl is-active rsyslog` does not print `active`. With rsyslog running, the lines are
  usually copied to `/var/log/syslog` too, which is kept on its own schedule.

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

Start PostgreSQL, then give the restore helper a custom-format dump, such as a daily
backup. Without a path it only prints the usage. It asks for confirmation before replacing
existing database objects:

```sh
docker compose up -d db
./scripts/restore_backup.sh backups/daily/2026-12-24.dump
```

## Scripts

Run these from the repository root. Two files in `scripts/` are not run by themselves:
`security_accepted.txt` lists the findings that the weekly security check leaves out, and
`wikidata_api.py` holds the Wikidata queries of the scripts below.

Compose does not publish the database to your computer, so the scripts that use it run in the `api`
image. Start the API, which also applies the migrations, then define this shortcut in your shell:

```sh
docker compose up -d --build api
```

```sh
run_script() {
  docker compose run --rm --user "$(id -u):$(id -g)" \
    -v ./data:/app/data -v ./frontend/src:/app/frontend/src:ro \
    api python "$@"
}
```

The first mount keeps downloaded data in `data/` on your computer. The second gives the scripts the
app's list of languages. The image holds the scripts as of the last build.

### Location data

A new database gets its countries and cities from `backups/cities.dump`:
[restore](#database-restore) it before the API starts for the first time. The repository is public,
so this dump and `backups/airports.dump` hold rows of location tables only, and a test fails on any
other. To make one again, restore it into a throwaway database, load the new data, empty every other
table with `TRUNCATE ... RESTART IDENTITY`, so that no id counter tells how many rows it had, and
run `pg_dump -Fc` with an `--exclude-table-data` for each of them. The scripts below add cities,
translated names (GeoNames and Wikidata) and populations ([GeoNames](https://www.geonames.org/), CC
BY 4.0, and Wikidata). GeoNames downloads are cached in `data/geonames/` (ignored by git) and
Wikidata ones in `data/wikidata/` (committed). `--dry-run` rolls back the database changes, but
still writes the downloads and caches.

**`import_cities.py`** adds the countries and cities of the large and international airports listed
by [OurAirports](https://ourairports.com/data/), and gives countries their OurAirports names and ISO
codes. Options: `--dry-run`.

```sh
run_script scripts/import_cities.py
```

**`populate_location_names.py`** adds GeoNames names of countries and cities. Options:
`--country TR`, `--language ru`, `--dry-run`.

```sh
run_script scripts/populate_location_names.py
```

**`populate_wikidata_country_names.py`** and **`populate_wikidata_city_names.py`** add names where
one is still missing, and never replace a name. Options: `--dry-run`, `--refresh` (download again
instead of using the cache).

```sh
run_script scripts/populate_wikidata_country_names.py
run_script scripts/populate_wikidata_city_names.py
```

**`populate_city_populations.py`** sets city populations from the GeoNames files in
`data/geonames/`. It does not download them: `populate_location_names.py`, or
`populate_wikidata_city_names.py --refresh`, downloads those of the countries it processes. Options: `--country TR`, `--dry-run`.

```sh
run_script scripts/populate_city_populations.py
```

**`populate_wikidata_city_populations.py`** replaces populations with the Wikidata ones where
Wikidata has them. Options: `--dry-run`, `--refresh`.

```sh
run_script scripts/populate_wikidata_city_populations.py
```

**`import_location_names.py`** imports your own names from a CSV file with the columns
`entity_type`, `entity_key`, `language_code` and `name`. The key is an ISO country code for a
`country` (`TR`) and `ISO|English name` for a `city` (`TR|Istanbul`).

```sh
run_script scripts/import_location_names.py data/names.csv
```

### Administration

**`create_superuser.py`** gives an existing user access to the admin panel. See [Admin](#admin).

```sh
docker compose exec api python scripts/create_superuser.py
```

**`restore_backup.sh`** restores a dump into the running `db` service, after asking for
confirmation. See [Database restore](#database-restore).

```sh
./scripts/restore_backup.sh backups/daily/2026-12-24.dump
```

**`google_drive_auth.py`** gets the `GOOGLE_REFRESH_TOKEN` for backup copies. Run it on your own
computer. See [Copies on Google Drive](#copies-on-google-drive).

```sh
uv run python scripts/google_drive_auth.py
```

**`ui_stack.sh`** starts a separate local stack with test data and without the bot, for checking the
web app in a browser. `up` builds it from your checkout and prints its address, `down` removes it
with its database and images. To sign in there, run
`localStorage.setItem('access_token', (await (await fetch('/api/auth/dev-login', {method: 'POST'})).json()).access_token)`
in the browser console and reload.

```sh
sh scripts/ui_stack.sh up
```

```sh
sh scripts/ui_stack.sh down
```

**`configure_labhealth_homepage.py`** is a one-time setup on the web server. It adds the locations
from [`deploy/nginx/labhealth-locations.conf`](deploy/nginx/labhealth-locations.conf) to the host
Nginx site `labhealth.pro`, keeps a copy of the old file, and reloads Nginx. It stops if the site
already has a `location /`.

```sh
sudo python3 scripts/configure_labhealth_homepage.py
```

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

### Changing models

The models are in `src/database.py`. To change them:

1. Before renaming or removing something, find what uses it, the scripts included:
   `grep -rnw <name> src bot scripts tests`.
2. Edit the models, then build `api` with them and let it create the migration:

   ```sh
   docker compose up -d --build api
   ```

   ```sh
   docker compose run --rm --user "$(id -u):$(id -g)" -v ./alembic:/app/alembic \
     api alembic revision --autogenerate -m "describe the change"
   ```

3. Read the new file in `alembic/versions/` before applying it:
   - A renamed table or column appears as a drop and an add, which loses its data. Use
     `op.rename_table` or `op.alter_column(..., new_column_name=...)` instead.
   - New values of an enum are not detected, and data is not moved for you. Write both by hand.
   - Older differences between the models and the database are listed too. Delete what your change
     does not need.
4. Apply it with `docker compose up -d --build api`.
5. Update `tests/factories.py` and the scripts, and run the tests. They fail if a script imports a
   model that is gone.

### Restoring airports

Airports were removed in commit `efef31c`. Their data is still in `backups/airports.dump`, and
commit `a99bbe0` has the last scripts that used them. The airports point to cities by ID, so this
works on a database that got its cities from `backups/cities.dump` or `backups/airports.dump`.

1. Copy the `Airport` and `AirportName` classes and `City.airports` from
   `git show efef31c^:src/database.py` into `src/database.py`, and import `Boolean` and `Float`
   from `sqlalchemy`.
2. Create and apply the migration, as in [Changing models](#changing-models).
3. Load the airports, then their names. One `pg_restore` of both tables loads the names first and
   fails. Don't restore the whole dump over a database in use: that removes its users.

   ```sh
   for table in airports airport_names; do
     docker compose exec -T db sh -c 'pg_restore --data-only --single-transaction --exit-on-error \
       -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t "$0" -t "$0_id_seq"' "$table" <backups/airports.dump
   done
   ```

4. Bring back the airport scripts, which run as they were:

   ```sh
   for name in import_airports populate_wikidata_airport_names report_airport_localization; do
     git show "a99bbe0:scripts/$name.py" >"scripts/$name.py"
   done
   git show a99bbe0:data/wikidata/airport_labels.json >data/wikidata/airport_labels.json
   ```

   To commit them, copy their lines back into `.flake8` from the same commit, or lint fails.

   `populate_location_names.py` and `import_location_names.py` also handled airports. Copy those
   parts back by hand from the same commit: other scripts need the current versions.

This brings back the data, not airports in the API or the web app.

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
