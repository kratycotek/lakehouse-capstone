#!/bin/env sh

set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    CREATE ROLE airflow WITH LOGIN PASSWORD '$AIRFLOW_DB_PASSWORD';
    CREATE ROLE lakekeeper WITH LOGIN PASSWORD '$LAKEKEEPER_DB_PASSWORD';
    CREATE ROLE ducklake WITH LOGIN PASSWORD '$DUCKLAKE_DB_PASSWORD';
    CREATE ROLE serving WITH LOGIN PASSWORD '$SERVING_DB_PASSWORD';
EOSQL

for name in airflow lakekeeper serving; do
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
      CREATE DATABASE $name OWNER $name;
      REVOKE CONNECT ON DATABASE $name FROM PUBLIC;
      GRANT CONNECT ON DATABASE $name TO $name;
EOSQL
done

for schema in gold silver; do
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
      CREATE DATABASE ducklake_$schema OWNER ducklake;
      REVOKE CONNECT ON DATABASE ducklake_$schema FROM PUBLIC;
      GRANT CONNECT ON DATABASE ducklake_$schema TO ducklake;
EOSQL
done
