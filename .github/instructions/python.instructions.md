---
applyTo: "**/*.py,**/pyproject.toml"
description: "Convenciones de Python del monorepo: Clean Architecture, tipado estricto, tests y configuración."
---

# Python en GenAI_PoCs

## Capas (Ports & Adapters)

- `domain/`: Python puro (dataclasses `frozen`/`slots`, `StrEnum`). Reglas de negocio deterministas. El LLM nunca decide negocio: decide el dominio. Sin imports de frameworks, nube ni base de datos.
- `application/`: casos de uso; dependen solo de puertos y del dominio.
- `ports/`: interfaces con `typing.Protocol` (tipado estructural, sin herencia).
- `adapters/`: única capa que importa SDKs (`memory` para tests; `postgres`, `azure_*`, `bedrock*`...).
- La composición (qué adaptador se usa) vive en factorías (`adapters/llm_factory.py`, `retrieval/cloud.py`, `booking_agent/guardrails.py`) o en el arranque del servicio, nunca dentro de un caso de uso.
- `harness` depende de `genaipocs_core`, nunca al revés.

## Paquetes

- Compartido: `packages/genaipocs_core` (extras opcionales por integración). Servicios en `services/<nombre>` con su `pyproject.toml`, añadidos a `[tool.uv.workspace]`, a `[tool.uv.sources]`, a `known-first-party` de ruff y a `files` de mypy en el `pyproject.toml` raíz.
- Dependencias: `uv add` (nunca editar `uv.lock` a mano). Extras pesados y opcionales (`evals`, `pii`) fuera de la CI, con sus tests saltados por `skipif` explícito (no `importorskip`).
- Fijar versiones con conflicto y explicar el motivo en un comentario (p. ej. `mcp<2.2` por `strands-agents`, `langchain-community<0.4.2` por `ragas`).

## Estilo y tipos

- `from __future__ import annotations`; `mypy --strict` con plugin de Pydantic; sin `Any` salvo en los bordes con librerías sin tipos (override en `pyproject.toml`).
- Línea de 100; reglas ruff `E, F, I, N, UP, B, SIM, ASYNC, RUF`.
- Comentarios solo donde aportan el porqué (en español). Docstring de módulo con el propósito y, en scripts, el uso.
- Async de punta a punta; SDKs síncronos (`boto3`) con `asyncio.to_thread`.
- Errores tipados por capa (`LLMError`, `NotFoundError`, `ConflictError`...) y traducidos en el borde (HTTP, resultado de tool).

## Configuración

- `genaipocs_core/config.py`: Pydantic Settings, variables anidadas con `__` (`BEDROCK__REGION`), secretos como `SecretStr` y `hide_input_in_errors=True` en todo `BaseSettings` con secretos (Pydantic imprime la entrada sin validar, antes de que sea `SecretStr`). Al añadir una variable: valor por defecto seguro, entrada en `.env.example` y test en `test_config.py`. Configuración remota (14 A.11): con `APP_CONFIG__ENDPOINT` en el shell, `RemoteConfigurationSource` lee App Configuration (clave `GRUPO:CAMPO` = variable `GRUPO__CAMPO`; prioridad shell → almacén → `.env`); una variable que salga de un recurso se publica también en `app_config.tf` (`local.app_config_infra_keys`). Un `BaseSettings` de servicio se suma con `with_remote_configuration` en `settings_customise_sources`.
- Por defecto todo es local y sin coste; la nube se activa solo de forma explícita por configuración.
- Hosts locales `127.0.0.1`, nunca `localhost`. Excepción: URLs que abre el navegador (`NEXTAUTH_URL`, `LANGFUSE_S3_MEDIA_UPLOAD_ENDPOINT` de Langfuse), que deben quedarse en `localhost` o el login falla.
- Si cambian variables, el agente **alinea él mismo el `.env` local** de Sergio con `.env.example` (orden, grupos y comentarios; nuevas con su valor por defecto; conserva sus valores y lo que tenga comentado a propósito) y le informa de qué ha cambiado. Sin imprimir valores (comparar claves, diff enmascarado) y sin poner valores con coste: esos se le proponen. Los valores de la nube salen de `terraform -chdir=infra/terraform/<nube> output` (con la CLI aislada). `AZURE_OPENAI__API_KEY` vacía = Entra ID.
- FastAPI con `from __future__ import annotations`: las dependencias (`Annotated[..., Depends(...)]`) a nivel de módulo; dentro de una *closure* no se resuelven y devuelven 422.

## Tests

- Adaptadores en memoria y fakes: deterministas, sin red ni coste. `pytest-asyncio` en modo `auto`.
- Herméticos: settings explícitos en cada test, nunca leídos de las variables del shell (`BEDROCK__*`, `AZURE_*` pueden estar definidas). `APP_CONFIG__*` la quita un fixture automático del `conftest.py` de la raíz; un test que necesite almacén usa `set_configuration_source(InMemoryConfigurationSource(...))`.
- Nombres de fichero de test únicos en todo el monorepo (`test_retrieval_api.py`, no otro `test_api.py`): mypy los trata como módulos globales.
- Antes de escribir un adaptador, leer la API instalada de la librería (firmas, código fuente): suele ir por delante de lo que se recuerda.
- `uv sync --all-packages` desinstala los extras opcionales (`evals`, `pii`, `redteam`, `llmops`); con uno instalado, `uv run --no-sync`.
- Integración: además del núcleo, los tests de Redis necesitan el perfil `scale` (`:6380`) y los contratos de colas los perfiles `sqs`, `servicebus` y `pubsub`; sin ellos se saltan. Los adaptadores de AWS (SQS, S3, S3 Vectors) también se prueban contra el AWS Emulator oficial (perfil `aws`) con la fixture `aws_emulator` del `conftest.py` de la raíz (desde la 9.P1, para que la usen todos los árboles de tests; los tests de servicios también: Step Functions en `orchestrator`), que lee las claves y el certificado de `.aws-emulator/9297/` (nunca `AWS_*` del shell). La subida de blobs del carril A de Azure, contra Azurite (perfil `azure`, `UseDevelopmentStorage=true`). Un solo `conftest.py` por árbol de tests: sin `__init__.py`, mypy trata dos como el mismo módulo. El emulador de Service Bus exige aceptar su EULA (`SERVICEBUS_ACCEPT_EULA=Y`; decisión de Sergio, ya aceptada en su `.env`). El de Cosmos DB (perfil `cosmos`, 4.P4) también: su imagen trae `/EULA-Container.txt` sin variable para aceptarla, y el candado es el entrypoint del compose (`COSMOS_ACCEPT_EULA=Y`, aceptada por Sergio el 07-12-2026); `test_cosmos_live.py` se salta sin el emulador y la CI no lo arranca.
- Integración con `@pytest.mark.integration` (excluida por defecto): `uv run pytest -m integration`, requiere `docker compose up -d` y migraciones.
- Un bug corregido lleva su test de regresión. Los tests de seguridad incluyen controles benignos (falsos positivos).
- Verificación mínima antes de dar algo por terminado: `uv run ruff check .` · `uv run ruff format --check .` · `uv run mypy` · `uv run pytest` (o el subconjunto afectado y después la suite).
