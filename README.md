# Bank POC – App de control de economía personal

## Objetivos
1. **Entender el gasto**: saber en qué se va el dinero cada mes.
2. **Presupuestar**: poner límites por categoría y recibir avisos al acercarte o superarlos.
3. **Ahorrar**: fijar metas con importe y fecha y seguir cómo avanzan.

## Requisitos funcionales (MVP)
- **RF1 Sincronización**: descargar los movimientos de Banco Sabadell (vía Enable Banking) de forma incremental, sin duplicados, y avisar cuando el consentimiento esté a punto de caducar.
- **RF2 Almacenamiento**: guardar los datos en PostgreSQL (staging y producción) o SQLite (desarrollo y tests), conservando también el JSON original.
- **RF3 Categorización** en tres pasos:
  1. Se aplican primero las reglas por comercio o concepto, ordenadas por prioridad.
  2. Si ninguna regla encaja, un modelo de IA sugiere categoría y nivel de confianza. Se elige en la configuración: **OpenRouter** (en la nube) o **llama.cpp** (en tu PC).
  3. El usuario confirma o corrige, y una corrección puede convertirse en regla nueva.

  Las sugerencias por debajo de la confianza mínima quedan pendientes de revisar.
- **RF4 Panel**: ingresos frente a gastos, gasto por categoría y evolución mensual.
- **RF5 Presupuestos**: uno mensual por categoría, con avisos al 80% y al 100%.
- **RF6 Metas**: importe objetivo, fecha y aportación mensual necesaria.
- **RF7 Movimientos**: listado con filtros y búsqueda, y exportación a CSV.

## Requisitos no funcionales
- **Stack**: FastAPI, React y PostgreSQL, todo con Docker Compose. En desarrollo y tests se usa SQLite; el esquema y las migraciones son compatibles con ambos.
- **Privacidad**: todo funciona en el PC del usuario salvo OpenRouter, que solo se usa si se activa. A OpenRouter se le envía únicamente el concepto, el importe y la fecha de cada movimiento; nunca el IBAN ni el titular.
- **Seguridad**: claves, `.env` y `session.json` fuera de Git y del código; en Docker se cargan como secretos o volúmenes.
- **Calidad**: tests y comprobaciones de código con ruff y pyright en el backend, y oxlint en el frontend.

## Fuera del MVP
- Varios bancos.
- Movimientos en efectivo.
- Inversiones.

## Desarrollo

Estructura: `backend/` (FastAPI, gestionado con `uv`) y `frontend/` (React con Vite y TypeScript, gestionado con `pnpm`).

```powershell
# Configuración
Copy-Item .env.example .env   # y rellena los valores
uv run --directory backend pre-commit install
```

### Arquitectura del backend

Arquitectura por capas en `backend/src/bank_poc/` (las dependencias apuntan hacia dentro):

| Capa | Contenido |
|---|---|
| `domain/` | Entidades (dataclasses puras) y reglas de negocio, sin dependencias de frameworks. |
| `application/` | Casos de uso (`use_cases/`) y puertos (`ports/`: repositorios, Unit of Work, pasarela bancaria, clasificador de IA). |
| `infrastructure/` | Adaptadores: SQLAlchemy (modelos declarativos, mappers dominio ↔ ORM, repositorios, Unit of Work), cliente Enable Banking, proveedores de LLM (OpenRouter, llama.cpp), scheduler. |
| `api/` | Routers FastAPI: validan la entrada, llaman a un caso de uso y traducen errores a HTTP. |

Toda la lógica de negocio vive en los casos de uso. Cada uno recibe un Unit of Work (que expone los repositorios y confirma o descarta los cambios) y, si lo necesita, la pasarela bancaria. Las entidades de dominio no conocen la base de datos: los repositorios consultan los modelos ORM (`models.py`) y devuelven entidades, y el `EntityTracker` de cada Unit of Work (`mappers.py`) traslada sus cambios a los modelos antes de cada consulta y al confirmar. Los tests unitarios usan dobles en memoria (`tests/fakes.py`); los de integración, la base de datos real.

### Entornos y base de datos

| Entorno | Base de datos | Cómo se arranca |
|---|---|---|
| Desarrollo | SQLite en `backend/data/finance.db` | `docker compose up` o `uv run` en local (comparten el fichero) |
| Tests | SQLite temporal (o Postgres con `--postgres`) | `uv run pytest` |
| Staging | PostgreSQL (proyecto `finance-staging`) | `docker-compose.yml` + `.env.staging` |
| Producción | PostgreSQL (proyecto `finance`) | `docker-compose.yml` + `.env` |

### Docker

```powershell
# Desarrollo (SQLite, con recarga en caliente): frontend en http://localhost:5173, API en http://localhost:8000
docker compose up -d --build

# Con el LLM local (llama.cpp): pon un modelo .gguf en ./models y define LLAMACPP_MODEL_FILE en .env
docker compose --profile local-llm up -d --build

# Producción (PostgreSQL + nginx): http://localhost:8080
docker compose -f docker-compose.yml up -d --build

# Staging (PostgreSQL + nginx, puede convivir con producción): http://localhost:8090
Copy-Item .env.staging.example .env.staging   # y rellena los valores
docker compose -f docker-compose.yml -p finance-staging --env-file .env.staging up -d --build

docker compose down
```

### Sin Docker

```powershell
# Backend
cd backend
uv sync
uv run ruff check . ; uv run pyright ; uv run pytest
uv run pytest --postgres   # los mismos tests contra PostgreSQL (necesita Docker, testcontainers)

# Migraciones (Alembic). En Docker se aplican solas al arrancar el backend.
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "describe change"

# Sincronización bancaria (desde backend/)
uv run python -m bank_poc.cli import-poc   # importa data/session.json y data/transactions.json del POC
uv run python -m bank_poc.cli sync         # sincroniza ahora todas las cuentas
uv run python -m bank_poc.cli categorize  # aplica las reglas a los movimientos sin categoría
uv run python -m bank_poc.cli categorize --ai --limit 200  # y la IA a los 200 más recientes que queden

# Frontend
cd frontend
pnpm install
pnpm dev
pnpm lint ; pnpm test ; pnpm build
```

### Conexión con el banco

1. Registra la URL de retorno (`ENABLE_BANKING_REDIRECT_URL`, por defecto `http://localhost:8000/api/bank/callback`) en el panel de Enable Banking.
2. `POST /api/bank/auth` con `{"aspsp_name": "Banco Sabadell"}` devuelve la URL del banco. Al autorizar, el banco vuelve a `/api/bank/callback`, que guarda la sesión y las cuentas, lanza la primera sincronización y redirige al frontend (`FRONTEND_URL/?bank=connected` o `?bank=error&reason=...`).
3. La sincronización es incremental y sin duplicados. Se ejecuta cada día (`SYNC_CRON`, por defecto a las 07:00 en `APP_TIMEZONE`), al arrancar si la última tiene más de 24 h, o a mano con `POST /api/sync`.
4. `GET /api/bank/status` indica los días que le quedan al consentimiento y si hay que renovarlo; `GET /api/sync/runs` muestra el historial de sincronizaciones.

Si ya tenías los ficheros del POC (`backend/data/session.json` y `transactions.json`), impórtalos una vez con `uv run python -m bank_poc.cli import-poc` (en Docker: `docker compose exec backend python -m bank_poc.cli import-poc`).

### Categorización

1. **Reglas**: la migración inicial crea las categorías y unas 120 reglas genéricas para comercios y conceptos españoles (Mercadona, Endesa, nómina, comisiones...). Se aplican por prioridad (menor primero) a todos los movimientos sin categoría, tras cada sincronización y con `cli categorize`. Pueden buscar en el concepto o en el ordenante/beneficiario, y ser `contains`, `exact` o `regex`; no distinguen mayúsculas ni acentos.
2. **IA**: si `LLM_PROVIDER` es `openrouter` o `llamacpp`, tras cada sincronización se envían a la IA solo los movimientos **nuevos** que ninguna regla categorizó. Para el histórico usa `cli categorize --ai --limit N`. El modelo recibe las categorías finales, ejemplos ya confirmados por ti (`AI_EXAMPLE_COUNT`) y lotes de `AI_BATCH_SIZE` movimientos. Antes de enviarlos se enmascaran los IBAN, los números largos (tarjetas, referencias) y las palabras de `AI_REDACT_TERMS` (p. ej. tu nombre).
3. **Revisión**: las sugerencias con confianza menor que `AI_CONFIDENCE_THRESHOLD` (0,8 por defecto) quedan pendientes.

| Endpoint | Uso |
|---|---|
| `GET /api/categories` | Categorías con su ruta (`Alimentación > Supermercado`). |
| `GET /api/review?limit=50&offset=0` | Sugerencias de la IA pendientes de revisar, de la más reciente a la más antigua. |
| `POST /api/transactions/{id}/category/confirm` | Confirma la categoría actual. |
| `PUT /api/transactions/{id}/category` | Corrige la categoría: `{"category_id": 12, "rule": {"pattern": "BAR PACO"}}`. Con `rule` se crea una regla y se aplica a los movimientos sin categoría y a las sugerencias sin confirmar. |

Las categorías confirmadas o puestas a mano nunca se sobrescriben. Las asignadas por reglas no se recalculan al crear reglas nuevas.
