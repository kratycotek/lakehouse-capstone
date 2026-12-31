#!/bin/bash
# Save the lakehouse to a folder: the lists of versions in PostgreSQL, and the files in the storage that they point to.
#   scripts/backup.sh [folder]        default: backups/<date and time>
# Order matters. The lists come first and the files after: files are never changed, only added, so every file a list
# names is still there when it is copied. Only the weekly maintenance deletes files, so it is paused meanwhile.
set -euo pipefail
FOLDER=${1:-backups/$(date +%Y-%m-%d_%H%M)}
mkdir -p "$FOLDER/storage"

airflow() { docker compose exec -T airflow-scheduler airflow "$@" >/dev/null 2>&1; }
if docker compose exec -T airflow-scheduler airflow dags list -o json --columns dag_id,is_paused 2>/dev/null |
    grep -Eq '"dag_id": "maintenance", "is_paused": "?False'; then
    airflow dags pause maintenance -y
    trap 'airflow dags unpause maintenance -y' EXIT # only if it was on
fi

for database in ducklake_silver ducklake_gold lakekeeper; do
    docker compose exec -T postgres pg_dump -U postgres -Fc "$database" >"$FOLDER/$database.dump"
done
docker run --rm --network container:"$(docker compose ps -q silo)" --user "$(id -u):$(id -g)" -e HOME=/tmp \
    --env-file <(grep -E '^SILO_ROOT_(USER|PASSWORD)=' .env) -v "$(realpath "$FOLDER")/storage:/backup" \
    --entrypoint /bin/sh pgsty/silo:RELEASE.2026-12-07T07-00-00Z -c '
        set -eu # a bucket that fails must not be hidden by the next one
        mc alias set lake http://localhost:9000 "$SILO_ROOT_USER" "$SILO_ROOT_PASSWORD" >/dev/null
        for bucket in bronze silver gold; do mc mirror --quiet "lake/$bucket" "/backup/$bucket" >/dev/null; done'
echo "Saved to $FOLDER: $(du -sh "$FOLDER" | cut -f1)"
