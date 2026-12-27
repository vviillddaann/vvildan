#!/bin/sh
# The local stack for checking the UI in a browser (compose.ui.yaml), without the bot.
#   sh scripts/ui_stack.sh up     build from this checkout, add test data, print the address
#   sh scripts/ui_stack.sh down   remove the stack, its database and images

set -eu

cd "$(dirname -- "$0")/.."

# One stack per checkout, apart from the usual one, whose database `down` must not remove.
# `-p` also overrides COMPOSE_PROJECT_NAME from a worktree's .env.
project=courier-ui-$(basename "$PWD" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9_\n-' '-')

# compose.yaml publishes the frontend on APP_PORT. Only to this machine, since dev-login asks for
# no password, and on a free port, so that stacks of parallel sessions do not collide.
export APP_PORT=127.0.0.1:0

compose() {
    docker compose -p "$project" -f compose.yaml -f compose.ui.yaml "$@"
}

sql() {
    compose exec -T db sh -c 'psql -qtA -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
}

case "${1:-}" in
    up)
        compose up -d --wait db

        # An empty database gets the country and city names for the city search. The dump has
        # an older schema, which the migrations bring up to date when `api` starts.
        # Assigned first, so that a failed query stops the script.
        empty=$(echo "SELECT to_regclass('users') IS NULL;" | sql)
        if [ "$empty" = t ]; then
            compose exec -T db sh -c 'pg_restore --single-transaction --exit-on-error \
                --no-owner --no-acl -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <backups/cities.dump
            # Only the names are wanted from it.
            echo 'DELETE FROM refresh_tokens; DELETE FROM users;' | sql
        fi

        # `frontend` brings up `api` with it, but not `bot`.
        compose up -d --build --wait frontend

        sql <<'SQL'
INSERT INTO users (tg_id, name, created_at) VALUES (1000000001, 'Dev User', now())
ON CONFLICT (tg_id) DO NOTHING;
SQL

        echo "http://localhost:$(compose port frontend 80 | sed 's/.*://')/webapp/"
        ;;
    down)
        compose down -v --rmi local
        ;;
    *)
        echo "Usage: sh scripts/ui_stack.sh up|down" >&2
        exit 2
        ;;
esac
