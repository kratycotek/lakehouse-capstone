#!/bin/sh
# The two logins that can only read. Runs at every start and is safe to repeat, so an existing database gets them too.
#   serving      Power BI and the agent: the published tables. The publish DAG grants them, table by table.
#   lake_reader  the agent's time travel: the list of versions and files of gold (decision 29). Not silver, not bronze.
set -eu

# format() with %L quotes the password, whatever characters it has.
psql -v ON_ERROR_STOP=1 -v password="$LAKE_READER_DB_PASSWORD" <<-'EOSQL'
	SELECT 'CREATE ROLE lake_reader LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'lake_reader') \gexec
	SELECT format('ALTER ROLE lake_reader PASSWORD %L', :'password') \gexec
	ALTER ROLE lake_reader SET default_transaction_read_only = on;
	GRANT CONNECT ON DATABASE ducklake_gold TO lake_reader;
EOSQL

psql -v ON_ERROR_STOP=1 -d ducklake_gold <<-'EOSQL'
	GRANT USAGE ON SCHEMA public TO lake_reader;
	GRANT SELECT ON ALL TABLES IN SCHEMA public TO lake_reader;
	ALTER DEFAULT PRIVILEGES FOR ROLE ducklake IN SCHEMA public GRANT SELECT ON TABLES TO lake_reader;
EOSQL

# Older versions of this project let the reader see every new table at once, also unfinished ones.
psql -v ON_ERROR_STOP=1 -d serving <<-'EOSQL'
	ALTER DEFAULT PRIVILEGES FOR ROLE ducklake REVOKE USAGE ON SCHEMAS FROM serving;
	ALTER DEFAULT PRIVILEGES FOR ROLE ducklake REVOKE SELECT ON TABLES FROM serving;
EOSQL
echo "The reading logins are ready"
