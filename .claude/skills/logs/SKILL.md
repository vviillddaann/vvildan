---
name: logs
description: Check the development VPS without changing it. Reports the state of each service on the VPS and the recent errors in its logs, with users' data masked. Use when the user asks how the development VPS or site is doing, whether it is up, or what its logs say. To repair a problem use the fix skill.
argument-hint: "[period, e.g. 2h or 7d] [regex]"
---

# Check the development VPS

The input is `$ARGUMENTS`: an optional period (`30m`, `2h`, `7d`; `24h` if none is given) and an
optional regex for other lines to show.

Only look: no restart, deploy or other change on the VPS. Run the commands from the repository root.

## 1. State of each service

```sh
ssh hostkey 'cd /home/bikmetle/vvildan && git log -1 --format="deployed: %h %s" && docker compose ps -a'
curl -sS -m 10 -o /dev/null -w 'web app: %{http_code}\n' https://labhealth.pro/webapp/
```

`db`, `api`, `bot` and `frontend` must each be listed and `Up`, `db` and `api` also `healthy`, and
the web app must answer 200. A service that is missing, `Exited`, `Restarting` or `unhealthy` is
down. One that has been `Up` for much less time than since it was `CREATED` has restarted.

A deploy updates the checkout before it builds, then takes the services down for a moment. If
services are missing or were only just created, check again in a few minutes before reporting
a fault: another session may be deploying.

## 2. Recent errors

```sh
sh .claude/skills/fix/logs.sh 24h
```

It takes the period and the regex as arguments and prints the errors and warnings of the VPS Nginx
and of every service. Read logs only through it: it masks users' data and secrets.

- A section shows its last 150 lines. When it leaves earlier ones out, its first line says so: use a
  shorter period.
- A long line has its middle cut out, marked `<N bytes cut>`.
- Nothing marks a gap between matches: lines that follow each other may be from far apart in time.
- If the script fails, report that the logs could not be read, which is not the same as no errors.

## How far back the logs go

The logs of `api`, `bot`, `frontend` and `db` are in the journal on the VPS, so they go back past
the last deploy. Each section's title says when its first line in the period was written. The
journal drops lines after about 14 days (`deploy/journald/retention.conf`), or sooner when it
reaches its size limit.

`No lines at all` means the journal has nothing from that service: it may be down, or its container
may log elsewhere. `sh .claude/skills/fix/logs.sh --running 24h` reads the running containers,
however they log, and nothing from removed ones.

## Lines that are not errors

A regex adds matching lines to the errors:

```sh
sh .claude/skills/fix/logs.sh 7d '/api/requests[^"]*" 4[0-9][0-9] '
```

The added lines count within the same 150 lines, so keep the regex narrow and run it besides the
plain run of step 2, not instead of it. It is applied after masking, so search for a path, a status
or a message, not for a name or an ID.

## 3. Report

- The deployed commit, then one line for each service and the web app.
- The errors, grouped by cause, with how often and when last, or "no errors since <period>". Say
  what each section covers when it is less than the period asked for.
- What needs attention. Offer the `fix` skill for a fault.

Masking cannot catch every name or free text: describe errors in your own words and keep log lines
out of commits, pull requests and cards.
