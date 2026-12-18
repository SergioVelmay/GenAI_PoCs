# Una imagen para los tres especialistas A2A; cada contenedor elige el suyo con el CMD:
#   docker build -f services/orchestrator/Dockerfile -t genaipocs-agents:local .
#   docker run --rm -p 127.0.0.1:8202:8000 -v ./.secrets:/run/secrets/genaipocs:ro \
#     -e A2A__PUBLIC_KEY_FILE=/run/secrets/genaipocs/mcp-dev-key.pub genaipocs-agents:local creative
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.17@sha256:10787c682e4184e4f290de1171fd4703dc63de99221f10fe1c99002ce7fa9acc /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# El lock del monorepo necesita todos los miembros del workspace; .dockerignore deja fuera datos.
COPY . .
RUN uv sync --frozen --no-dev --no-editable --package orchestrator

FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
RUN useradd --create-home --uid 10001 agent
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /app
USER agent
EXPOSE 8000
ENTRYPOINT ["python", "-m", "orchestrator.serve", "--host", "0.0.0.0", "--port", "8000"]
CMD ["knowledge"]
