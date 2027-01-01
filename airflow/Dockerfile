# Airflow plus this project's dependencies, at the versions in uv.lock.
# The code itself is mounted by compose.yml, so only dependency changes need a rebuild.
FROM apache/airflow:3.4.1-python3.12

COPY pyproject.toml uv.lock /tmp/project/
RUN cd /tmp/project \
    && uv export --frozen --no-default-groups --no-emit-project --no-hashes -o /tmp/requirements.txt \
    && uv pip install --no-cache -r /tmp/requirements.txt "apache-airflow==${AIRFLOW_VERSION}" \
    && uv pip check

# DuckDB downloads its extensions on first use. Do that once here, not in every new container.
RUN python -c "import duckdb; [duckdb.execute(f'INSTALL {e}') for e in ('httpfs', 'avro', 'iceberg', 'ducklake', 'postgres')]"
