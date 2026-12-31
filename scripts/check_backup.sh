#!/bin/bash
# Prove that a backup can be restored: start an empty PostgreSQL, load the lists of versions of silver and gold, and read
# every table from the saved files. For bronze, it checks that every file the catalog names is there.
#   scripts/check_backup.sh <folder>
# It never touches the running lakehouse.
set -euo pipefail
FOLDER=$(realpath "$1")
NAME=lakehouse-restore-check
docker run -d --rm --name "$NAME" -e POSTGRES_PASSWORD=check -v "$FOLDER:/backup:ro" postgres:17.12-trixie >/dev/null
trap 'docker rm -f "$NAME" >/dev/null' EXIT
until docker exec "$NAME" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1; do sleep 1; done
for database in ducklake_silver ducklake_gold; do
    docker exec "$NAME" createdb -U postgres "$database"
    docker exec "$NAME" pg_restore -U postgres --no-owner --no-privileges -d "$database" "/backup/$database.dump"
done

docker run --rm -i --user "$(id -u):0" -e HOME=/home/airflow --network "container:$NAME" -v "$FOLDER:/backup:ro" \
    --entrypoint python lakehouse-airflow:3.4.1 - <"$(dirname "$0")/check_backup.py"
