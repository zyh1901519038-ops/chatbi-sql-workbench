FROM node:22-slim AS web-build
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.18 /uv /usr/local/bin/uv
WORKDIR /app/backend
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/app ./app
COPY --from=web-build /build/web/dist /app/web/dist
RUN groupadd --gid 1000 user \
    && useradd --uid 1000 --gid user --create-home user \
    && mkdir -p /app/data \
    && chown -R user:user /app
ENV PATH="/app/backend/.venv/bin:$PATH" \
    PUBLIC_DEMO_MODE=true DATABASE_PATH=/app/data/chatbi.db PORT=7860
USER user
EXPOSE 7860
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
