#!/bin/sh
# Errors from production: the VPS Nginx logs and the Docker container logs, with secrets and
# contacts masked. Filtering runs locally, so only the masked lines are printed.
#
#   sh .claude/skills/fix/logs.sh            # last 24 hours
#   sh .claude/skills/fix/logs.sh 2h         # minutes, hours or days: 30m, 2h, 7d
#   sh .claude/skills/fix/logs.sh 2h match   # also keep lines matching this regex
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

mask() {
    sed -E \
        -e 's/[0-9]{6,}:[A-Za-z0-9_-]{30,}/<bot-token>/g' \
        -e 's/eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/<jwt>/g' \
        -e 's#(://)[^/@ ]+:[^/@ ]+@#\1<credentials>@#g' \
        -e 's/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/<email>/g' \
        -e 's/\?[^ "]+/?<query>/g' \
        -e 's/\[parameters: .*/[parameters: <masked>]/' \
        -e 's/(DETAIL: +Key \([^)]*\)=)\(.*\)/\1(<masked>)/' \
        -e "/STATEMENT:/s/'[^']*'/'<masked>'/g" \
        -e 's/(^|[^0-9.:-])\+?[0-9]{7,15}([^0-9]|$)/\1<number>\2/g' \
        -e 's/([0-9]{1,3}\.){3}[0-9]{1,3}/<ip>/g'
}

# show <title> <lines of context after a match> <text>
show() {
    echo "=== $1"
    printf '%s\n' "$3" |
        { grep -iE -A"$2" -e "error|exception|traceback|warning|critical|fatal|\" 5[0-9][0-9] $extra" ||
            echo "No matching lines since $since."; } |
        mask |
        tail -n 150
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
