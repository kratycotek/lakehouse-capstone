# Airflow plus this project's dependencies, at the versions in uv.lock.
# The code itself is mounted by compose.yml, so only dependency changes need a rebuild.
FROM apache/airflow:3.4.1-python3.12

COPY pyproject.toml uv.lock /tmp/project/
RUN cd /tmp/project \
    && uv export --frozen --no-dev --no-emit-project --no-hashes -o /tmp/requirements.txt \
    && uv pip install --no-cache -r /tmp/requirements.txt "apache-airflow==${AIRFLOW_VERSION}" \
    && uv pip check
