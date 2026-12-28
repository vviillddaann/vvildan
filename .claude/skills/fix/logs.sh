#!/bin/sh
# Errors from the development VPS: the Nginx logs and the Docker container logs, with secrets and
# users' data masked. The container logs are read from the journal, which keeps them across
# deploys. Masking and filtering run locally, so only the masked lines are printed.
# Agents read the VPS logs through this script only. Patterns cannot catch every name or free
# text in an unexpected message.
#
#   sh .claude/skills/fix/logs.sh            # last 24 hours
#   sh .claude/skills/fix/logs.sh 2h         # minutes, hours or days: 30m, 2h, 7d
#   sh .claude/skills/fix/logs.sh 2h match   # also keep masked lines matching this regex
#   sh .claude/skills/fix/logs.sh --running 10m   # only the running containers, as after a deploy
set -eu

running=
if [ "${1:-}" = --running ]; then
    running=1
    shift
fi

since="${1:-24h}"
extra="${2:+|$2}"

number="${since%[mhd]}"
case "$number" in
    "" | "$since" | *[!0-9]*) echo "Use a period such as 30m, 2h or 7d, not: $since" >&2; exit 1 ;;
esac
case "$since" in
    *m) minutes=$number ;;
    *h) minutes=$((number * 60)) ;;
    *d) minutes=$((number * 1440)) ;;
esac

# Some database errors and statements quote raw values, line breaks included. Such a value is masked
# up to a line that starts like the next log record or the next part of a Python traceback. A level
# counts only as a logger writes it: padded by uvicorn, or followed by the logger's name. In a
# PostgreSQL log the further lines of a value start with a tab, so a value cannot end its own masking
# there. In a statement, only a literal that does not close on its line is such a value.
#
# Left unmasked on purpose:
# - An unquoted value, as in first_name=Jane: it has no end, and tracebacks are full of name=value.
# - A line of user text in a logger's exact form ends the masking of a value in the api and bot
#   logs: a traceback has nothing that tells them apart.
# Masked although harmless: an exception group, a uvicorn CRITICAL line or an Alembic line of a
# logger without a dot that follows a value. Ending there would let user text end it more easily.
mask_values() {
    LC_ALL=C awk '
        in_value && (/^([A-Za-z0-9_.-]+ +[|] )?(\[SQL: |INFO:     |WARNING:  |(DEBUG|ERROR):    |(DEBUG|INFO|WARNING|ERROR|CRITICAL):[A-Za-z0-9_.]+:)/ ||
            /^([A-Za-z0-9_.-]+ +[|] )?(DEBUG|INFO |WARNI|ERROR|CRITI) \[[a-z_]+([.][a-z_]+)+\] / ||
            /^([A-Za-z0-9_.-]+ +[|] )?(The above exception was the direct cause of the following exception|During handling of the above exception, another exception occurred):[[:space:]]*$/ ||
            /^([A-Za-z0-9_.-]+ +[|] )?[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9:.]+ [^ ]+ \[[0-9]+\] /) {
            in_value = 0
        }
        in_value {
            prefix = match($0, /^[A-Za-z0-9_.-]+ +[|] /) ? substr($0, 1, RLENGTH) : ""
            print prefix "<masked>"
            next
        }
        {
            # PostgreSQL starts the further lines of a statement with a tab.
            line = $0
            sub(/^[A-Za-z0-9_.-]+ +[|] /, "", line)
            in_statement = /STATEMENT:/ || (in_statement && line ~ /^\t/)
            # Literals that close on their line are set aside, so a quote that is left opens a value.
            if (in_statement) gsub(/\047[^\047]*\047/, "\001")
            quoting = "Failing row contains [(]|(invalid input (syntax|value) for [^:]*|value out of range): \""
            # The first of them on the line: a literal may itself hold the words of an error.
            opens = match($0, in_statement ? quoting "|\047" : quoting)
            # The key of a row, unless the line goes on as PostgreSQL does after the values. A
            # bracket alone may be part of a value.
            if (!opens && match($0, /DETAIL: +Key [(][^)]*[)]=[(]/))
                opens = substr($0, RSTART + RLENGTH) !~ /[)] (already exists|is not present|is still referenced|is duplicated|conflicts with)/
            if (opens) {
                $0 = substr($0, 1, RSTART + RLENGTH - 1)
                $0 = $0 "<masked>" (/[(]$/ ? ")." : /\047$/ ? "\047" : "\"")
                in_value = 1
            }
            gsub(/\001/, "\047<masked>\047")
            print
        }
    '
}
# Phone numbers written in groups without a plus or brackets, such as 8 999 123-45-67.
groups='[0-9]{3}[ -]([0-9]{3}[ -][0-9]{2}[ -]?[0-9]{2}|[0-9]{3}[ -][0-9]{4}|([0-9]{2}[ -]){2}[0-9]{2})'
groups="$groups|[0-9]{2}[ -][0-9]{3}[ -][0-9]{2}[ -]?[0-9]{2}"
# Fields that hold what users typed, as printed objects, dicts and JSON name them.
fields='password_hash|first_name|last_name|full_name|display_name|username|file_name|name|phone_number|phone|title|text|caption|comment|body|bio|description'
# Public IPv6 addresses, which start with 2 or 3: in full, or shortened with "::".
hex='[0-9A-Fa-f]{1,4}'
ipv6="[23][0-9A-Fa-f]{3}((:$hex){7}|(:$hex){0,5}::($hex(:$hex){0,5})?)"

mask() {
    number='s/(^|[^0-9.])\+?[0-9]{7,15}([^0-9]|$)/\1<number>\2/g'
    # Each step is checked: a failed one must not leave an empty text that looks like a clean log.
    values=$(mask_values) || return
    # In the C locale a byte that is not UTF-8 cannot end a match early.
    printf '%s\n' "$values" | LC_ALL=C sed -E \
        -e 's/[0-9]{6,}:[A-Za-z0-9_-]{30,}/<bot-token>/g' \
        -e 's/eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/<jwt>/g' \
        -e 's#(://)[^/@ ]+:[^/@ ]+@#\1<credentials>@#g' \
        -e 's/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/<email>/g' \
        -e 's/(^|[^A-Za-z0-9_])@[A-Za-z][A-Za-z0-9_]{3,31}/\1<username>/g' \
        -e 's#\<(t\.me|telegram\.me|telegram\.dog)/(joinchat/)?[A-Za-z0-9_+-]+#\1/\2<username>#g' \
        -e 's#\<[A-Za-z][A-Za-z0-9_]{3,31}\.t\.me\>#<username>.t.me#g' \
        -e 's/\?[^ "]+/?<query>/g' \
        -e 's/\[parameters: .*/[parameters: <masked>]/' \
        -e 's/(DETAIL: +Key \([^)]*\)=)\(.*\)/\1(<masked>)/' \
        -e 's/(invalid input for query argument \$[0-9]+: ).*/\1<masked>/' \
        -e 's/input_value=.*(, input_type=)/input_value=<masked>\1/' \
        -e '/input_value=<masked>, input_type=/!s/input_value=.*/input_value=<masked>/' \
        -e 's/(Content: ).*/\1<masked>/' \
        -e "s/([\"']input[\"']: ).*/\1<masked>/" \
        -e "s/(\<($fields)[\"']?(=| ?: ?))('([^'\\\\]|\\\\.)*'|\"([^\"\\\\]|\\\\.)*\")/\1<masked>/g" \
        -e "s/(\<($fields)[\"']?(=| ?: ?))[\"'].*/\1<masked>/" \
        -e "s/(\<($fields)\\\\*[\"']?(=| ?: ?)\\\\+[\"']).*/\1<masked>/" \
        -e "s/(\<($fields)\\\\+[\"'](=| ?: ?))[\"'].*/\1<masked>/" \
        -e 's/\+ ?[0-9]([ ().-]{0,2}[0-9]){6,14}/<number>/g' \
        -e 's/([0-9][ -]?)?\([0-9]{3,5}\)[ -]?[0-9]{2,4}([ -]?[0-9]{2,4}){1,2}/<number>/g' \
        -e "s/(^|[^0-9A-Za-z.-])([0-9][ -])?($groups)([^0-9]|\$)/\1<number>\6/g" \
        -e "$number" \
        -e "$number" \
        -e 's/([0-9]{1,3}\.){3}[0-9]{1,3}/<ip>/g' \
        -e "s/(^|[^0-9A-Za-z\$])$ipv6/\1<ip>/g"
}

# Cuts the middle out of long lines. More of the end is kept than of the start: a request line has
# its status there, before the referer and user agent. Keeps the last 150 lines and says so when earlier ones are left out. It reads masked lines only: a value
# cut in two could slip past its pattern.
shorten() {
    LC_ALL=C awk '
        length($0) > 500 {
            head = substr($0, 1, 200)
            tail = substr($0, length($0) - 299)
            # Never half of a UTF-8 character.
            sub(/[\300-\367][\200-\277]*$/, "", head)
            sub(/^[\200-\277]+/, "", tail)
            $0 = head " <" length($0) - length(head) - length(tail) " bytes cut> " tail
        }
        { last[NR % 150] = $0 }
        END {
            if (NR > 150) print "Section cut: only the last 150 of " NR " lines are shown."
            for (i = NR > 150 ? NR - 149 : 1; i <= NR; i++) print last[i % 150]
        }
    '
}

# The time of the first journal entry, then the lines the containers printed, from the entries as
# JSON. Docker splits a line of more
# than 16 KiB into parts. They are joined, so that masking sees the whole line. Parts whose first
# one is not there are left out: what names their value went with it.
lines_of() {
    python3 -I -c '
import json
import sys
from datetime import datetime, timezone


def write(message):
    sys.stdout.buffer.write(message + b"\n")


parts = {}
start = None
for entry in map(json.loads, filter(str.strip, sys.stdin)):
    if start is None:
        start = int(entry["__REALTIME_TIMESTAMP"]) / 1_000_000
        start = datetime.fromtimestamp(start, timezone.utc)
        write(start.strftime("%Y-%m-%d %H:%M UTC").encode())
    message = entry["MESSAGE"]
    # A list of bytes when the line is not UTF-8.
    message = bytes(message) if isinstance(message, list) else message.encode()
    split = entry.get("CONTAINER_PARTIAL_ID")
    if split:
        if split not in parts and entry["CONTAINER_PARTIAL_ORDINAL"] != "1":
            continue
        parts[split] = parts.get(split, b"") + message
        if entry["CONTAINER_PARTIAL_LAST"] != "true":
            continue
        message = parts.pop(split)
    write(message)
for message in parts.values():
    write(message)
'
}

# show <title> <lines of context after a match> <text>
show() {
    echo "=== $1"
    # Told apart from a log without errors: the service may be down, or log somewhere else.
    if [ -z "$3" ]; then
        echo "No lines at all since $since."
        return
    fi
    # Masked before filtering, which could drop the line that a later one is masked by.
    masked=$(printf '%s\n' "$3" | mask) || {
        status=$?
        echo "Masking failed, so the log is not shown." >&2
        exit "$status"
    }
    status=0
    # -a: without it, a line with a byte that is not UTF-8 counts as binary data and is left out.
    found=$(printf '%s\n' "$masked" |
        grep -a -iE --no-group-separator -A"$2" -e "error|exception|traceback|warning|critical|fatal|panic|\[(warn|crit|alert|emerg)\]|\" 5[0-9][0-9] $extra") || status=$?
    # grep exits with 1 when nothing matches, and with more when it fails.
    case $status in
        0) printf '%s\n' "$found" | shorten ;;
        1) echo "No matching lines since $since." ;;
        *) echo "grep failed, so the log was not searched." >&2; exit "$status" ;;
    esac
}

# Nginx on the VPS. Its logs are readable only with sudo, and are shared with other sites.
password=$(sed -n 's/^SUDO_PASSWORD=//p' "$(git rev-parse --show-toplevel)/.env" |
    sed -e "s/^[\"']//" -e "s/[\"']$//")
# Results are assigned first, so a failed ssh stops the script instead of looking like a clean log.
raw=$(printf '%s\n' "$password" | ssh hostkey "date -d '$minutes minutes ago' '+%Y/%m/%d %H:%M:%S' &&
    sudo -S -p '' sh -c 'cd /var/log/nginx && zcat -f \$(ls -tr access.log* error.log*)'")

# The first line is the start of the period in the VPS time zone. Keep this app's later lines.
nginx=$(printf '%s\n' "$raw" | awk '
    NR == 1 { cutoff = $0; next }
    !/"[A-Z]+ \/(webapp|api|admin|health)[\/? ]/ && !/127\.0\.0\.1:8080/ { next }
    / server: / && !/ server: (www\.)?labhealth\.pro,/ { next }
    /^[0-9][0-9][0-9][0-9]\// { if ($1 " " $2 >= cutoff) print; next }
    match($0, /\[[0-9][0-9]\/[A-Z][a-z][a-z]\/[0-9][0-9][0-9][0-9]:/) {
        month = (index("JanFebMarAprMayJunJulAugSepOctNovDec", substr($0, RSTART + 4, 3)) + 2) / 3
        time = sprintf("%s/%02d/%s %s", substr($0, RSTART + 8, 4), month,
            substr($0, RSTART + 1, 2), substr($0, RSTART + 13, 8))
        if (time >= cutoff) print
    }')
show "VPS nginx: errors and 5xx responses" 0 "$nginx"

# container <service> <lines of context after a match>
# Read from the journal, since `docker compose logs` has nothing from the containers that a deploy
# removed. With --running that is what is wanted, so their errors are not taken for new ones. The
# journal of other programs is readable only with sudo. `courier` is the project name in
# compose.yaml.
fields_read=MESSAGE,CONTAINER_PARTIAL_ID,CONTAINER_PARTIAL_ORDINAL,CONTAINER_PARTIAL_LAST
container() {
    if [ -n "$running" ]; then
        text=$(ssh hostkey "cd /home/bikmetle/vvildan && docker compose logs --no-color --since ${minutes}m $1 2>&1")
        show "docker: $1, running container" "$2" "$text"
        return
    fi
    entries=$(printf '%s\n' "$password" | ssh hostkey "sudo -S -p '' journalctl -q --no-pager \
--since=-${minutes}m -o json --all --output-fields=$fields_read CONTAINER_NAME=courier-$1-1")
    lines=$(printf '%s\n' "$entries" | lines_of)
    first=$(printf '%s\n' "$lines" | sed -n 1p)
    text=$(printf '%s\n' "$lines" | sed 1d)
    show "docker: $1${first:+, lines from $first}" "$2" "$text"
}

container frontend 0
container api 25
container bot 25
container db 3
