FROM node:22-slim AS frontend
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.10 /uv /bin/uv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
COPY --from=frontend /app/dist /app/frontend/dist
ENV FRONTEND_DIST=/app/frontend/dist PATH="/app/backend/.venv/bin:$PATH"
EXPOSE 8470
CMD ["python", "-m", "dispatchsim", "--host", "0.0.0.0"]
