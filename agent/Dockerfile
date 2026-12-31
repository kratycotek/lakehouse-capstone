FROM python:3.12.16-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

COPY --from=ghcr.io/astral-sh/uv:0.11.26 /uv /bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
# DuckDB downloads these on first use. The user below has no home folder, so they get a fixed place.
ENV DUCKDB_EXTENSION_DIRECTORY=/opt/duckdb
RUN python -c "import duckdb; con = duckdb.connect(config={'extension_directory': '/opt/duckdb'}); [con.execute(f'INSTALL {e}') for e in ('ducklake', 'postgres', 'httpfs')]"
COPY analyst analyst
COPY app app

# The chats live in a volume, which takes over the owner of this folder.
RUN useradd --uid 1000 agent && install -d -o agent /data
USER agent
CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8501"]
