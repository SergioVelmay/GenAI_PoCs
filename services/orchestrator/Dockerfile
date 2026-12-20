# Una imagen para los tres especialistas A2A; cada contenedor elige el suyo con el CMD:
#   docker build -f services/orchestrator/Dockerfile -t genaipocs-agents:local .
#   docker run --rm -p 127.0.0.1:8202:8000 -v ./.secrets:/run/secrets/genaipocs:ro \
#     -e A2A__PUBLIC_KEY_FILE=/run/secrets/genaipocs/mcp-dev-key.pub genaipocs-agents:local creative
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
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
RUN uv sync --frozen --no-dev --no-editable --package orchestrator ${CLOUD:+--extra "$CLOUD"}

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN useradd --create-home --uid 10001 agent
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /app
USER agent
EXPOSE 8000
ENTRYPOINT ["python", "-m", "orchestrator.serve", "--host", "0.0.0.0", "--port", "8000"]
CMD ["knowledge"]
