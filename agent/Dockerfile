FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.26 /uv /bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY analyst analyst
COPY app app

# The chats live in a volume, which takes over the owner of this folder.
RUN useradd --uid 1000 agent && install -d -o agent /data
USER agent
CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8501"]
