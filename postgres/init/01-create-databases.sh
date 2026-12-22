#!/bin/env sh

set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    CREATE ROLE airflow WITH LOGIN PASSWORD '$AIRFLOW_DB_PASSWORD';
    CREATE ROLE lakekeeper WITH LOGIN PASSWORD '$LAKEKEEPER_DB_PASSWORD';
    CREATE ROLE ducklake WITH LOGIN PASSWORD '$DUCKLAKE_DB_PASSWORD';
    CREATE ROLE serving WITH LOGIN PASSWORD '$SERVING_DB_PASSWORD';
EOSQL

for name in airflow lakekeeper; do
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
      CREATE DATABASE $name OWNER $name;
      REVOKE CONNECT ON DATABASE $name FROM PUBLIC;
EOSQL
done

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
  CREATE DATABASE ducklake_silver OWNER ducklake;
  CREATE DATABASE ducklake_gold OWNER ducklake;
  CREATE DATABASE serving OWNER ducklake;
  REVOKE CONNECT ON DATABASE ducklake_silver, ducklake_gold, serving FROM PUBLIC;
  GRANT CONNECT ON DATABASE serving TO serving;
EOSQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname serving <<-EOSQL
  ALTER DEFAULT PRIVILEGES FOR ROLE ducklake GRANT USAGE ON SCHEMAS TO serving;
  ALTER DEFAULT PRIVILEGES FOR ROLE ducklake GRANT SELECT ON TABLES TO serving;
EOSQL
