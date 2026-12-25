# One image recipe for every service; compose passes the service name.
FROM python:3.13-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
WORKDIR /app
ARG SERVICE
COPY pyproject.toml uv.lock ./
COPY libs libs
COPY services services
RUN uv sync --frozen --no-dev --no-editable --package "$SERVICE"

FROM python:3.13-slim
ARG SERVICE
# Only Caddy (locally) or CloudFront can reach the services, so trust their X-Forwarded-* headers (https in production).
ENV SERVICE=$SERVICE PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 FORWARDED_ALLOW_IPS="*"
WORKDIR /app
RUN useradd --system app
COPY --from=build /app/.venv .venv
COPY services/$SERVICE/alembic.ini ./
COPY services/$SERVICE/migrations migrations
USER app
# Migrate, then serve. root-path makes /docs work behind the /api/<service> prefix.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn --factory $(echo $SERVICE | tr - _).main:create_app --host 0.0.0.0 --port 8000 --root-path /api/$SERVICE"]
