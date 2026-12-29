#!/bin/bash
# Load a range of days into bronze, one run per day, and then build silver and gold once.
# Use it through make:  make backfill            the four months of the project
#                       make backfill FROM=2016-12-03 TO=2016-12-06
# Safe to run again: it only loads days that are missing or failed.
set -euo pipefail
FROM=$1
TO=$2

airflow() { docker compose exec -T airflow-scheduler airflow "$@" 2>/dev/null; }
days() { # count the days in this state. An error must not look like 0 days.
    local runs
    runs=$(airflow dags list-runs ingest_ga --start-date "$FROM" --end-date "$TO" --limit 1000 --state "$1" -o plain) || return 1
    grep -c '^ingest_ga' <<<"$runs" || true
}

# While it is paused, transform doesn't start after every loaded day.
airflow dags pause transform -y >/dev/null
trap 'echo "Stopped early. transform is still paused: run this command again to continue."; exit 1' ERR INT

airflow dags unpause ingest_ga -y >/dev/null
echo "Loading $FROM to $TO"
airflow backfill create --dag-id ingest_ga --from-date "$FROM" --to-date "$TO" --reprocess-behavior failed >/dev/null

while sleep 20; do
    queued=$(days queued)
    running=$(days running)
    [ "$((queued + running))" -eq 0 ] && break
    echo "$(date +%H:%M:%S)  $((queued + running)) day(s) to go"
done
failed=$(days failed)
loaded=$(days success)
trap - ERR INT
airflow dags unpause transform -y >/dev/null
airflow dags trigger transform >/dev/null
echo "Bronze: $loaded day(s) loaded, $failed failed. Silver and gold are now being built by transform."
[ "$failed" -eq 0 ] || { echo "See the failed days in the ingest_ga grid, then run this command again."; exit 1; }
