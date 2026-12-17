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
- **RF4 Panel**: ingresos frente a gastos, gasto por categoría, evolución mensual y evolución del saldo (total y por cuenta).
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
| `application/` | Casos de uso (`use_cases/`: una clase por área funcional, p. ej. `BudgetUseCases`, con un método público por caso de uso) y puertos (`ports/`: repositorios, Unit of Work, pasarela bancaria, clasificador de IA). |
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

Requisitos: Python 3.15 con [uv](https://docs.astral.sh/uv/) y Node 26 con [pnpm](https://pnpm.io/). Ejecuta la aplicación en dos terminales:

```powershell
# Terminal 1: backend en http://localhost:8000 (SQLite en backend/data/finance.db)
cd backend
uv sync
uv run alembic upgrade head               # crea o actualiza la base de datos
uv run uvicorn bank_poc.main:app --reload

# Terminal 2: frontend en http://localhost:5173 (Vite redirige /api al backend)
cd frontend
pnpm install
pnpm dev
```

- Arranca el backend desde `backend/`: lee `../.env` (el de la raíz) y `.env`, y las rutas relativas (`DATA_DIR`, `ENABLE_BANKING_KEY`) parten de ahí. Por eso la clave va como `ENABLE_BANKING_KEY=../keys/tu-clave.pem` (en Docker se sustituye por el secreto).
- No ejecutes a la vez el backend local y el de Docker: usan el mismo puerto (8000) y el mismo fichero SQLite.
- Para usar PostgreSQL en lugar de SQLite, define `DATABASE_URL=postgresql+psycopg://usuario:contraseña@localhost:5432/finance`.
- Con llama.cpp, usa `LLAMACPP_BASE_URL=http://localhost:8081/v1` (el host `llamacpp` solo existe dentro de Docker) y arráncalo con `docker compose --profile local-llm up -d llamacpp` o con tu propio `llama-server`.
- Para probar el build de producción sin nginx: `pnpm build ; pnpm preview` sirve `dist/` en http://localhost:4173 con el mismo proxy de `/api`. Pon `FRONTEND_URL=http://localhost:4173` para que la vuelta del banco llegue a esa versión.

Tests, migraciones y CLI:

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
pnpm lint ; pnpm test ; pnpm build
pnpm exec prettier --check .
```

### Conexión con el banco

1. Registra la URL de retorno (`ENABLE_BANKING_REDIRECT_URL`, por defecto `http://localhost:8000/api/bank/callback`) en el panel de Enable Banking.
2. `POST /api/bank/auth` con `{"aspsp_name": "Banco Sabadell"}` devuelve la URL del banco. Al autorizar, el banco vuelve a `/api/bank/callback`, que guarda la sesión y las cuentas, lanza la primera sincronización y redirige al frontend (`FRONTEND_URL/?bank=connected` o `?bank=error&reason=...`).
3. La sincronización es incremental y sin duplicados. Se ejecuta cada día (`SYNC_CRON`, por defecto a las 07:00 en `APP_TIMEZONE`), al arrancar si la última tiene más de 24 h, o a mano con `POST /api/sync`.
4. `GET /api/bank/status` indica los días que le quedan al consentimiento y si hay que renovarlo; `GET /api/sync/runs` muestra el historial de sincronizaciones.
5. `PUT /api/bank/accounts/{id}` con `{"ignored": true}` deja una cuenta fuera del panel y de los presupuestos (también desde Ajustes). Se sigue sincronizando y aparece en Movimientos; si se filtra por ella (`account_id`), sí cuenta.

Si ya tenías los ficheros del POC (`backend/data/session.json` y `transactions.json`), impórtalos una vez con `uv run python -m bank_poc.cli import-poc` (en Docker: `docker compose exec backend python -m bank_poc.cli import-poc`).

### Categorización

1. **Reglas**: la migración inicial crea las categorías y unas 120 reglas genéricas para comercios y conceptos españoles (Mercadona, Endesa, nómina, comisiones...). Se aplican por prioridad (menor primero) a todos los movimientos sin categoría, tras cada sincronización y con `cli categorize`. Pueden buscar en el concepto o en el ordenante/beneficiario, y ser `contains`, `exact` o `regex`; no distinguen mayúsculas ni acentos.
2. **IA**: si `LLM_PROVIDER` es `openrouter` o `llamacpp`, tras cada sincronización se envían a la IA solo los movimientos **nuevos** que ninguna regla categorizó. Para el histórico usa `cli categorize --ai --limit N`. El modelo recibe las categorías finales, ejemplos ya confirmados por ti (`AI_EXAMPLE_COUNT`) y lotes de `AI_BATCH_SIZE` movimientos. Antes de enviarlos se enmascaran los IBAN, los números largos (tarjetas, referencias) y las palabras de `AI_REDACT_TERMS` (p. ej. tu nombre).
3. **Revisión**: las sugerencias con confianza menor que `AI_CONFIDENCE_THRESHOLD` (0,8 por defecto) quedan pendientes. El proveedor, los modelos y el umbral también se pueden cambiar desde la app (`PUT /api/settings/ai`), sin reiniciar.

| Endpoint | Uso |
|---|---|
| `GET /api/categories` | Categorías con su ruta (`Alimentación > Supermercado`). |
| `GET /api/review?limit=50&offset=0` | Sugerencias de la IA pendientes de revisar, de la más reciente a la más antigua. |
| `POST /api/transactions/{id}/category/confirm` | Confirma la categoría actual. |
| `PUT /api/transactions/{id}/category` | Corrige la categoría: `{"category_id": 12, "rule": {"pattern": "BAR PACO"}}`. Con `rule` se crea una regla y se aplica a los movimientos sin categoría y a las sugerencias sin confirmar. |

Las categorías confirmadas o puestas a mano nunca se sobrescriben. Las asignadas por reglas no se recalculan al crear reglas nuevas.

### API

La documentación interactiva está en `http://localhost:8000/docs`. Las cantidades son decimales en texto (`"-45.20"`, negativas para cargos) y los meses van como `YYYY-MM`. Los errores devuelven `{"detail": "..."}` con 404 (no existe), 409 (conflicto, p. ej. un duplicado) o 422 (datos no válidos).

**Movimientos**

| Endpoint | Uso |
|---|---|
| `GET /api/transactions` | Movimientos, del más reciente al más antiguo: `{"total": 120, "items": [...]}`. Paginación con `limit` (1–500, 50 por defecto) y `offset`. Filtros: `date_from`, `date_to`, `account_id`, `category_id` (incluye sus subcategorías), `uncategorized`, `min_amount`, `max_amount` y `text`. |
| `GET /api/transactions/export` | Los mismos filtros, en CSV (UTF-8 con BOM, para Excel). |

`text` busca en el concepto y en el ordenante/beneficiario sin distinguir mayúsculas. Los acentos de la búsqueda son opcionales (`nómina` encuentra `NOMINA`), pero los del texto no (`cafeteria` no encuentra `Cafetería`). Las fechas son la de contabilización, o la de valor si el movimiento está pendiente.

**Categorías y reglas**

| Endpoint | Uso |
|---|---|
| `GET/POST /api/categories`, `GET/PUT/DELETE /api/categories/{id}` | Categorías: `{"name": "Mascotas", "kind": "expense"}` o `{"name": "Veterinario", "parent_id": 40}` (las subcategorías heredan el tipo). Solo se borran las que no tienen subcategorías; con `?reassign_to=ID` sus movimientos y reglas pasan a otra categoría (sus presupuestos se borran). |
| `GET /api/rules?category_id=`, `GET/PUT/DELETE /api/rules/{id}` | Reglas. |
| `POST /api/rules` | Crea una regla (`{"category_id": 12, "pattern": "BAR PACO", "field": "description", "match_type": "contains", "priority": 100}`) y la aplica a los movimientos sin categoría y a las sugerencias de la IA sin confirmar (también al editarla, si está activa). |
| `POST /api/rules/preview` | Prueba un patrón sin guardarlo: cuántos movimientos coinciden, a cuántos se aplicaría y una muestra de los más recientes. |

**Panel** (los abonos son ingresos y los cargos gastos, sea cual sea su categoría; las categorías solo desglosan los totales; las cuentas ignoradas no cuentan)

| Endpoint | Uso |
|---|---|
| `GET /api/dashboard/monthly?from_month=&to_month=&account_id=` | Ingresos, gastos y neto por mes (los 12 últimos por defecto). |
| `GET /api/dashboard/categories?kind=expense&grouping=category` | Gasto (o ingreso con `kind=income`) por categoría, de mayor a menor (el mes actual por defecto). `grouping=top` agrupa por categoría principal. |
| `GET /api/dashboard/trends?kind=expense&grouping=top` | Evolución mensual por categoría (los 6 últimos meses por defecto). |
| `GET /api/dashboard/balances?from_month=&to_month=` | Saldo de cada cuenta y total a final de cada mes (los 12 últimos por defecto). |
| `GET /api/dashboard/insights?month=YYYY-MM` | Recupera el resumen guardado del mes, o `null` si no existe, sin llamar a la IA. |
| `POST /api/dashboard/insights?month=YYYY-MM` | Genera y guarda un resumen y recomendaciones, sustituyendo el anterior del mes solo si se genera correctamente. Envía el mes, ingresos, gastos, neto, saldo total y hasta diez categorías principales de gasto con sus importes; no envía movimientos individuales. |

El saldo se reconstruye hacia atrás desde el más reciente que da el banco, también al consultar meses anteriores al último movimiento, restando los importes: Sabadell solo informa del saldo real en la primera página de movimientos (los 20 más recientes); en las demás lo da relativo al inicio de cada página (de ahí los `0.00` cada 20 movimientos).

El resumen de IA se genera solo al pulsar «Generar resumen» o «Reemplazar resumen» y puede enviar esos datos financieros y nombres de categorías a un proveedor externo, según la configuración de Ajustes. Se conserva uno por mes junto con su fecha de generación; no se actualiza automáticamente al cambiar los datos. Es orientativo y puede contener errores.

**Presupuestos y objetivos**

| Endpoint | Uso |
|---|---|
| `GET/POST /api/budgets`, `GET/PUT/DELETE /api/budgets/{id}` | Límite mensual de una categoría de gasto (y sus subcategorías): `{"category_id": 5, "start_month": "2026-01", "limit_amount": "300"}`. Se aplica desde `start_month` hasta que otro de la misma categoría lo sustituya. |
| `GET /api/budgets/status?month=2026-03` | Gasto y estado de cada presupuesto en el mes (el actual por defecto): `ok`, `warning` desde el 80 % o `exceeded` al llegar al 100 %. |
| `GET/POST /api/goals`, `GET/PUT/DELETE /api/goals/{id}` | Objetivos de ahorro: `{"name": "Viaje", "target_amount": "1200", "target_date": "2026-08-01", "current_amount": "200"}`. Incluyen el progreso y la aportación mensual necesaria (el mes actual cuenta). |
| `POST /api/goals/{id}/contributions` | Suma una aportación (`{"amount": "100"}`; negativa para retirar). |

**Ajustes de IA**

| Endpoint | Uso |
|---|---|
| `GET /api/settings/ai` | Valores efectivos, los elegidos en la app y si la IA está activa. |
| `PUT /api/settings/ai` | `{"llm_provider": "openrouter", "openrouter_model": null, "llamacpp_model": null, "confidence_threshold": "0.7"}`. Se guardan en la base de datos y tienen prioridad sobre `.env`; `null` vuelve al valor de `.env`. |

### Cliente TypeScript

El frontend usa un cliente tipado ([openapi-fetch](https://openapi-ts.dev/openapi-fetch/)) generado del esquema OpenAPI. Tras cambiar la API, regenera ambos (un test del backend falla si `openapi.json` no está al día):

```powershell
cd backend
uv run python -m bank_poc.cli openapi --output ../frontend/src/api/openapi.json
cd ../frontend
pnpm generate:api   # src/api/schema.d.ts
```

### Frontend

React + TypeScript (Vite), [shadcn/ui](https://ui.shadcn.com/) con Tailwind, TanStack Query para los datos y React Router. Los textos están en español; las cantidades y fechas se formatean con `Intl` (`es-ES`, EUR).

| Página | Ruta | Contenido |
|---|---|---|
| Panel | `/` | Ingresos, gastos y neto por mes, evolución del saldo (total y por cuenta), gasto por categoría, tendencias y estado de los presupuestos del mes. |
| Movimientos | `/transactions` | Tabla paginada con filtros (guardados en la URL), cambio de categoría (opcionalmente creando una regla) y exportación a CSV. |
| Revisión | `/review` | Sugerencias de la IA pendientes: confirmar o corregir cada una (opcionalmente creando una regla). |
| Presupuestos | `/budgets` | Límites mensuales por categoría con su progreso. |
| Objetivos | `/goals` | Objetivos de ahorro, aportaciones y aportación mensual necesaria. |
| Reglas | `/rules` | Reglas (con vista previa de coincidencias) y árbol de categorías. |
| Ajustes | `/settings` | Conexión con el banco y consentimiento, cuentas que cuentan en el panel, sincronización manual con su historial y ajustes de IA. |

Las páginas se cargan bajo demanda (rutas `lazy`), y React va en un chunk aparte. En desarrollo, Vite redirige `/api` al backend (`VITE_API_PROXY_TARGET`, `http://localhost:8000` por defecto); en producción lo hace nginx, que además sirve `index.html` para cualquier ruta de la SPA.

Los tests (Vitest + Testing Library) renderizan las páginas con las rutas reales y una API simulada (`src/test/mockApi.ts`, `src/test/render.tsx`), así que no necesitan el backend.
