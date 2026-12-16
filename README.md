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

# POC actual (desde backend/; los datos se guardan en backend/data/)
uv run python -m bank_poc.poc.authorize
uv run python -m bank_poc.poc.transactions

# Frontend
cd frontend
pnpm install
pnpm dev
pnpm lint ; pnpm test ; pnpm build
```
