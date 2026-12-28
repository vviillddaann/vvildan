#!/bin/sh
# Errors from the development VPS: the Nginx logs and the Docker container logs, with secrets and
# users' data masked. Masking and filtering run locally, so only the masked lines are printed.
# Agents read the VPS logs through this script only. Patterns cannot catch every name or free
# text in an unexpected message.
#
#   sh .claude/skills/fix/logs.sh            # last 24 hours
#   sh .claude/skills/fix/logs.sh 2h         # minutes, hours or days: 30m, 2h, 7d
#   sh .claude/skills/fix/logs.sh 2h match   # also keep masked lines matching this regex
set -eu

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

# Some database errors quote raw values, line breaks included. Such a value is masked up to a line
# that starts like the next log record or the next part of a Python traceback. A level counts only
# as a logger writes it: padded by uvicorn, or followed by the logger's name. In a PostgreSQL log
# the further lines of a value start with a tab, so a value cannot end its own masking there.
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
        match($0, /Failing row contains [(]|(invalid input (syntax|value) for [^:]*|value out of range): "/) {
            head = substr($0, 1, RSTART + RLENGTH - 1)
            print head "<masked>" (head ~ /[(]$/ ? ")." : "\"")
            in_value = 1
            next
        }
        { print }
    '
}
# Phone numbers written in groups without a plus or brackets, such as 8 999 123-45-67.
groups='[0-9]{3}[ -]([0-9]{3}[ -][0-9]{2}[ -]?[0-9]{2}|[0-9]{3}[ -][0-9]{4}|([0-9]{2}[ -]){2}[0-9]{2})'
groups="$groups|[0-9]{2}[ -][0-9]{3}[ -][0-9]{2}[ -]?[0-9]{2}"
# Fields that hold what users typed, as printed objects, dicts and JSON name them.
fields='password_hash|first_name|last_name|full_name|display_name|username|name|phone_number|phone|title|text|caption|comment|body'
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
        -e 's#\<(t\.me|telegram\.me)/[A-Za-z0-9_+-]+#\1/<username>#g' \
        -e 's/\?[^ "]+/?<query>/g' \
        -e 's/\[parameters: .*/[parameters: <masked>]/' \
        -e 's/(DETAIL: +Key \([^)]*\)=)\(.*\)/\1(<masked>)/' \
        -e "/STATEMENT:/s/'[^']*'/'<masked>'/g" \
        -e 's/(invalid input for query argument \$[0-9]+: ).*/\1<masked>/' \
        -e 's/input_value=.*(, input_type=)/input_value=<masked>\1/' \
        -e '/input_value=<masked>, input_type=/!s/input_value=.*/input_value=<masked>/' \
        -e 's/(Content: ).*/\1<masked>/' \
        -e "s/([\"']input[\"']: ).*/\1<masked>/" \
        -e "s/(\<($fields)[\"']?(=|: ?))('([^'\\\\]|\\\\.)*'|\"([^\"\\\\]|\\\\.)*\")/\1<masked>/g" \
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

# show <title> <lines of context after a match> <text>
show() {
    echo "=== $1"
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
container() {
    text=$(ssh hostkey "cd /home/bikmetle/vvildan && docker compose logs --no-color --since ${minutes}m $1 2>&1")
    show "docker: $1" "$2" "$text"
}

container frontend 0
container api 25
container bot 25
container db 3
