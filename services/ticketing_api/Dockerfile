# API de ticketing (fase 1). Imagen base y una variante por nube (GHCR, --build-arg CLOUD=azure|aws|gcp):
#   docker build -f services/ticketing_api/Dockerfile -t genaipocs-ticketing-api:local .
#   docker run --rm -p 127.0.0.1:8000:8000 -e POSTGRES__HOST=host.docker.internal \
#     genaipocs-ticketing-api:local
# Necesita PostgreSQL con las migraciones aplicadas (alembic, fuera de la imagen). La variante de
# nube trae el SDK con el que se pide el token de PostgreSQL (Entra ID, IAM o Cloud SQL IAM).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.17@sha256:10787c682e4184e4f290de1171fd4703dc63de99221f10fe1c99002ce7fa9acc /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# El lock del monorepo necesita todos los miembros del workspace; .dockerignore deja fuera datos.
COPY . .
# CLOUD=azure|aws|gcp añade el extra de esa nube (sus SDK); vacío, la imagen base sin ninguno.
ARG CLOUD=""
RUN uv sync --frozen --no-dev --no-editable --package ticketing-api ${CLOUD:+--extra "$CLOUD"}

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN useradd --create-home --uid 10001 ticketing
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /app
USER ticketing
EXPOSE 8000
ENTRYPOINT ["uvicorn", "ticketing_api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
