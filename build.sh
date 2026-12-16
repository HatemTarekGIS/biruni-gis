#!/bin/sh
key="$DRIVE_KEY"; on="${DRIVE_ENABLED:-true}"
case "$key" in *[!A-Za-z0-9_-]*) key="";; esac
[ "$on" = "true" ] || on=false
list=$(grep -E '^[0-9a-f]{64}$' blocked.txt 2>/dev/null | sed 's/.*/"&"/' | paste -sd, -)
printf '{"key":"%s","driveEnabled":%s,"blocked":[%s]}\n' "$key" "$on" "$list" > config.json
