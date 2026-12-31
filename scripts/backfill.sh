#!/bin/bash
# Load a range of days into bronze, one run per day, and then build silver and gold once.
# Use it through make:  make backfill            the whole period, FIRST_DAY to LAST_DAY in .env
#                       make backfill FROM=2016-12-03 TO=2016-12-06     a part of it
# Safe to run again: it only loads days that are missing or failed.
set -euo pipefail

# Refuses days outside the period, and days that Google doesn't have.
days=$(docker compose exec -T airflow-scheduler python -m lakehouse.period "$@")
read -r FROM TO <<<"$days"

airflow() { docker compose exec -T airflow-scheduler airflow "$@" 2>/dev/null; }
progress() { # "waiting loaded failed", then the failed days. An error must not look like 0 days.
    local runs
    runs=$(airflow dags list-runs ingest_ga --start-date "$FROM" --end-date "$TO" --limit 1000 -o json) || return 1
    docker compose exec -T airflow-scheduler python -m lakehouse.backfill "$FROM" "$TO" <<<"$runs"
}

# While it is paused, transform doesn't start after every loaded day.
airflow dags pause transform -y >/dev/null
trap 'echo "Stopped early. transform is still paused: run this command again to continue."; exit 1' ERR INT

airflow dags unpause ingest_ga -y >/dev/null
echo "Loading $FROM to $TO"
airflow backfill create --dag-id ingest_ga --from-date "$FROM" --to-date "$TO" --reprocess-behavior failed >/dev/null

while sleep 20; do
    found=$(progress) # on its own line, so that an error stops the script
    read -r waiting loaded failed failed_days <<<"$found"
    [ "$waiting" -eq 0 ] && break
    echo "$(date +%H:%M:%S)  $waiting day(s) to go"
done
trap - ERR INT
airflow dags unpause transform -y >/dev/null
airflow dags trigger transform >/dev/null
echo "Bronze: $loaded day(s) loaded, $failed failed. Silver and gold are now being built by transform."
[ "$failed" -eq 0 ] || { echo "Failed or never started: $failed_days. See the ingest_ga grid, then run this command again."; exit 1; }
