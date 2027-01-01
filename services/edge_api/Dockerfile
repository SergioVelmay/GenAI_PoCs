# Puerta pública de Genaipocs (fase 10). Imagen base y una variante por nube (GHCR, --build-arg CLOUD=azure|aws|gcp):
#   docker build -f services/edge_api/Dockerfile -t genaipocs-edge-api:local .
#   docker run --rm -p 127.0.0.1:8200:8000 -v ./data/synthetic:/app/data/synthetic:ro \
#     -e EDGE__AUTH=none -e EDGE__CASES_BACKEND=memory genaipocs-edge-api:local
# Detrás de un balanceador, fijar `--forwarded-allow-ips` con su rango (ver identity.py): el CMD
# por defecto solo confía en 127.0.0.1.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.17@sha256:10787c682e4184e4f290de1171fd4703dc63de99221f10fe1c99002ce7fa9acc /uv /bin/uv
# pystemmer (vía llama-index-retrievers-bm25) no publica wheel para linux/arm64: se compila.
# El compilador solo está en esta etapa; la imagen final no lo lleva.
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# El lock del monorepo necesita todos los miembros del workspace; .dockerignore deja fuera datos.
COPY . .
# CLOUD=azure|aws|gcp añade el extra de esa nube (sus SDK); vacío, la imagen base sin ninguno.
ARG CLOUD=""
RUN uv sync --frozen --no-dev --no-editable --package edge-api ${CLOUD:+--extra "$CLOUD"}

FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
RUN useradd --create-home --uid 10001 edge
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /app
USER edge
EXPOSE 8000
ENTRYPOINT ["uvicorn", "edge_api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
CMD ["--forwarded-allow-ips", "127.0.0.1"]
