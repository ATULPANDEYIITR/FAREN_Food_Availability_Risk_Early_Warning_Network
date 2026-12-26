# FAREN — Food Availability Risk Early-Warning Network

**An explainable, source-aware workspace for monitoring food availability indicators and prioritising operational review.**

FAREN brings inventory cover, price movement, inbound lead time, supplier coverage and demand pressure into one consistent risk view. It provides a responsive dashboard, a documented scoring model, a small JSON API and durable local storage.

> **Important:** The default workspace is seeded with synthetic demonstration observations. It is not a live market feed, a food-security assessment, a shortage prediction or an official government system. Operator-submitted records are attributed but are not independently verified. Validate signals with trusted local sources and qualified decision-makers before acting.

## What is included

- **Risk overview:** observation count, average risk, active watch signals and critical observations.
- **Commodity exposure:** compare average risk scores by commodity and inspect priority signals.
- **Observation register:** filter by region and commodity, search across market, commodity and source fields, browse server-paginated results, inspect source attribution and export the current page to CSV.
- **Observation capture:** record stock cover, recent price movement, lead time, supplier coverage and demand pressure.
- **Explainable scoring:** every record includes its overall score, component scores, weights and suggested review actions.
- **Historical analytics:** daily and weekly risk trends use recorded observations only, with explicit UTC buckets and no interpolation of missing dates.
- **Robust anomaly review:** source-specific median and median absolute deviation (MAD) compare a latest value with at least five earlier records for the same region, market, commodity and provenance type. Invalid and future-dated observations are excluded.
- **Scenario lab:** apply bounded changes to a selected observation and inspect the resulting score, severity and component contributions without saving the scenario.
- **Streaming request protection:** request bodies are byte-counted even when sent in chunks without a Content-Length header.
- **Empty-state clarity:** a fresh database is identified explicitly instead of being labelled as operator data.
- **Persistent storage:** SQLite with parameterised queries, constraints, indexes and write-ahead logging.
- **API:** versioned endpoints and an OpenAPI reference at `/api/docs`.
- **Identity and permissions:** optional authenticated accounts with admin, operator and viewer roles, revocable sessions, CSRF protection, login throttling and administrator audit review.
- **Recovery:** an online SQLite backup command that includes committed WAL data and verifies the copied database integrity.
- **Operations:** environment configuration, health endpoint, Docker image, Compose deployment and GitHub Actions CI, including a container build and smoke test.
- **Accessibility and responsive layout:** semantic sections, labelled controls, keyboard focus states, reduced-motion support and mobile layouts.

## Quick start

### Requirements

- Python 3.11 or newer.
- pip.

### Run locally

```bash
python -m venv .venv
```

Activate the virtual environment:

```bash
# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate
```

Install the application and test dependencies:

```bash
python -m pip install --upgrade pip
python -m pip install -e ".[test]"
```

Start FAREN:

```bash
python main.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The API reference is at [http://127.0.0.1:8000/api/docs](http://127.0.0.1:8000/api/docs).

The first run creates `data/faren.sqlite3` and inserts nine synthetic example observations if the database is empty and demo data is enabled. The dashboard labels these records as synthetic.

### Alternative entry point

After installing the package, run:

```bash
faren
```

## Configuration

Use `.env.example` as the configuration reference and set the variables in your shell or deployment environment. The application reads environment variables directly; it does not automatically parse a `.env` file. Docker Compose reads a project-level `.env` file for variable substitution.

| Variable | Default | Description |
|---|---|---|
| `FAREN_HOST` | `127.0.0.1` | Bind address. Use `0.0.0.0` inside a container. |
| `FAREN_PORT` | `8000` | HTTP port, from 1 to 65535. |
| `FAREN_DB_PATH` | `data/faren.sqlite3` | SQLite database file. Use a persistent volume in deployment. |
| `FAREN_DEMO_DATA` | `true` | Seed synthetic examples only when the database is empty. Set `false` for a production data environment. |
| `FAREN_LOG_LEVEL` | `info` | Uvicorn logging level. |
| `FAREN_AUTH_ENABLED` | `false` in local development | Require authenticated accounts. Docker Compose defaults this to `true`. |
| `FAREN_BOOTSTRAP_ADMIN_USERNAME` | unset | Initial administrator username, required with the initial password when the first account is created. |
| `FAREN_BOOTSTRAP_ADMIN_PASSWORD` | unset | Unique initial administrator password, 16–128 characters. |
| `FAREN_COOKIE_SECURE` | follows authentication setting | Set `true` when served over HTTPS. |
| `FAREN_SESSION_HOURS` | `8` | Session lifetime, from 1 to 24 hours. |
| `FAREN_MAX_REQUEST_BYTES` | `1048576` | Maximum request body size, from 1 KiB to 10 MiB. |

`FAREN_DEMO_DATA=false` does not delete existing synthetic records. Use a new, empty database for a clean production dataset. Never place a database containing sensitive operational information in source control.

## Using the dashboard

1. Start the service and confirm the connection indicator reads **Connected**.
2. Review the workspace status card. It identifies whether records are synthetic, operator-submitted or mixed.
3. Filter the overview by region and commodity.
4. Review commodity exposure and the priority queue. The observation register shows the latest inputs and source attribution.
5. Add a new record using **Record an observation**. The server validates the numeric ranges, records the source name and calculates the risk assessment.
6. Export the visible observation set as CSV for a controlled hand-off or separate analysis.

## Risk model

FAREN calculates a deterministic, weighted 0–100 **triage score**. A higher score indicates a stronger combination of availability-pressure signals. It is not a statistically trained model and should not be described as a probability of shortage.

| Component | Weight | Normalisation |
|---|---:|---|
| Inventory cover | 30% | 0 days maps to 100 pressure; 30 or more days maps to 0. |
| Supplier coverage | 25% | `100 - supply_coverage_pct`. |
| Price movement | 20% | Positive 7-day price change is scaled to 100 at +30%; price decreases do not add shortage pressure. |
| Inbound lead time | 15% | 21 or more days maps to 100 pressure. |
| Demand pressure | 10% | 100% or more above baseline maps to 100 pressure; negative values add no pressure. |

Each component is clipped to the range 0–100 before applying its weight. The weighted contributions are summed and rounded to one decimal place.

| Score | Level | Intended use |
|---:|---|---|
| 0–29.9 | Low | Routine monitoring. |
| 30–49.9 | Moderate | Review the input signals and monitor the next reporting interval. |
| 50–69.9 | High | Prioritise corroboration and a supply-continuity review. |
| 70–100 | Critical | Escalate for prompt human review and validate the source data. |

The thresholds and weights are transparent configuration in `src/faren/domain.py`. They are initial operating assumptions, not empirically calibrated thresholds. A production deployment should validate them against local history, commodity-specific behaviour and documented decision outcomes.

Suggested actions are generated from the strongest components. They are prompts for review, not automatic procurement, pricing, allocation or policy decisions.

## Data dictionary

| Field | Meaning | Validation |
|---|---|---|
| `region` | Operating region or zone | 2–80 characters |
| `market` | Market, warehouse or facility label | 2–120 characters |
| `commodity` | Food commodity | 2–80 characters |
| `observed_at` | Time of observation | ISO 8601 datetime; naive values are interpreted as UTC |
| `stock_days` | Estimated days of usable stock cover | 0–365 |
| `price_change_pct` | Price change over the preceding seven days | -100% to +1000% |
| `lead_time_days` | Expected inbound replenishment lead time | 0–365 days |
| `supply_coverage_pct` | Share of planned supply currently expected to be fulfilled | 0–100% |
| `demand_pressure_pct` | Demand above or below the chosen baseline | -100% to +500% |
| `source_name` | Name of the reporting source | 2–120 characters |
| `source_type` | Provenance category set by the application | `synthetic` or `operator` |

The application does not prescribe a universal measurement protocol for these fields. Organisations must define units, reporting cadence, source hierarchy, validation and audit procedures before operational use.

## API

All application endpoints are under `/api/v1`.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Service status, version, data mode (`empty`, `synthetic-demo`, `mixed` or `operator-submitted`), exact record count and per-source `source_counts`. |
| `GET` | `/options` | Available region and commodity filter values. Requires an authenticated account when authentication is enabled. |
| `POST` | `/auth/login` | Authenticate and issue an HttpOnly session cookie. |
| `GET` | `/auth/me` | Return the current authentication state and account role. |
| `POST` | `/auth/logout` | Revoke the current session. Requires CSRF validation. |
| `POST` | `/auth/password` | Change the signed-in user password, revoke all their sessions and require sign-in again. |
| `GET` | `/auth/users` | List workspace accounts. Administrator only. |
| `POST` | `/auth/users` | Create an admin, operator or viewer account. Administrator only. |
| `PATCH` | `/auth/users/{user_id}/status` | Activate/deactivate an account and revoke its sessions. Administrator only. |
| `POST` | `/auth/users/{user_id}/password` | Reset an account password and revoke its sessions. Administrator only. |
| `GET` | `/auth/audit` | Read the paginated audit trail. Administrator only. |
| `GET` | `/observations` | Searchable, server-paginated observations with calculated assessments. Optional `region`, `commodity`, `q` (up to 120 characters), `limit` (1–500) and `offset` (0–1,000,000). |
| `POST` | `/observations` | Validate and store an operator observation. Returns HTTP 201. |
| `GET` | `/alerts` | Highest-scoring observations at Moderate level or above. Optional `limit` (1–100). |
| `GET` | `/summary` | Aggregate metrics, score distribution, commodity risk and top alerts. Optional `region`, `commodity`, `q`. |
| `GET` | `/analytics/trends` | Historical daily or weekly observations and average risk. Optional `days` (1–365), `bucket` (`day` or `week`), `region`, `commodity`, `q`. |
| `GET` | `/analytics/anomalies` | Latest adverse deviations from a same-market baseline. Requires at least five prior records. Optional `region`, `commodity`, `q`, `baseline_window` (5–30). |
| `POST` | `/scenarios/assess` | Compare a baseline observation with bounded what-if changes. Does not persist either the scenario or its result. |

The observation response preserves the original `items` and page-local `count` fields and adds `total_count`, `limit`, `offset` and `has_more`. Search is a parameterised substring match across region, market, commodity and source name. The same optional `q` search is available on the summary, trend and anomaly endpoints. The dashboard fetches 25 observations per page; Previous and Next controls request only the required page. The `/health` response includes exact provenance totals under `source_counts`, while `/options` reads distinct filter values directly from SQLite.

Summary, trend and anomaly responses analyse at most the latest 10,000 filtered observations per request to bound memory use. They expose `analysis_truncated`, `analysis_limit` and the total matching record count so callers can detect when an aggregate is based on a capped window.

Interactive API documentation: `/api/docs`. OpenAPI JSON: `/api/openapi.json`.

### Example: submit an observation

```bash
curl -X POST http://127.0.0.1:8000/api/v1/observations \
  -H "Content-Type: application/json" \
  -d '{
    "region": "North Zone",
    "market": "Aster Hub",
    "commodity": "Rice",
    "observed_at": "2026-12-24T08:00:00Z",
    "stock_days": 12,
    "price_change_pct": 8.5,
    "lead_time_days": 9,
    "supply_coverage_pct": 82,
    "demand_pressure_pct": 12,
    "source_name": "Local operations desk"
  }'
```

The server assigns `source_type=operator`; clients cannot mark an observation as synthetic or assign a different provenance category through this endpoint. Invalid ranges, blank required fields and unknown properties are rejected.

### Example: assess a non-persistent scenario

```bash
curl -X POST http://127.0.0.1:8000/api/v1/scenarios/assess \
  -H "Content-Type: application/json" \
  -d '{
    "baseline": {
      "region": "North Zone",
      "market": "Aster Hub",
      "commodity": "Rice",
      "observed_at": "2026-12-24T08:00:00Z",
      "stock_days": 12,
      "price_change_pct": 8.5,
      "lead_time_days": 9,
      "supply_coverage_pct": 82,
      "demand_pressure_pct": 12,
      "source_name": "Operator submitted"
    },
    "adjustments": {
      "stock_days_delta": -3,
      "price_change_delta_pct": 5,
      "lead_time_delta_days": 2,
      "supply_coverage_delta_pct": -10,
      "demand_pressure_delta_pct": 10
    }
  }'
```

The response includes baseline and scenario scores, component contribution changes, the applied changes after boundary clipping, and an explicit `persisted: false` flag. It is a deterministic sensitivity analysis, not a forecast.

## Architecture

```text
Browser dashboard (HTML / CSS / vanilla JavaScript)
                  │ same-origin JSON requests
                  ▼
          FastAPI application
       ┌──────────┼────────────┐
       ▼          ▼            ▼
  Validation   Risk engine   API responses
       │          │
       └──────┬───┘
              ▼
       SQLite repository
       (parameterised SQL)
```

- `src/faren/domain.py` contains pure risk-scoring logic and review suggestions.
- `src/faren/schemas.py` defines request validation.
- `src/faren/storage.py` owns SQLite schema, seed data and persistence.
- `src/faren/api.py` exposes the API and serves the static dashboard.
- `src/faren/static/` contains the accessible single-page interface.
- `src/faren/config.py` reads environment settings.

The default deployment is a single application process with a local SQLite database. For high-volume multi-instance workloads, replace SQLite with a managed database and define authentication, authorisation, tenancy, audit, backup and retention controls before public deployment.

## Testing and development

Install the test extra and run:

```bash
python -m compileall -q src main.py tests
python -m pytest -q
python -m pip check
```

The test suite covers risk boundaries, component explainability, SQLite observations/authentication, PostgreSQL case persistence, event history, optimistic locking, role/assignment access control, API validation, text search, pagination, provenance aggregates and request-size limits.

## Deployment with Docker

Copy `.env.example` to `.env` and replace both the bootstrap administrator password and PostgreSQL password with unique secrets before the first start:

```bash
cp .env.example .env
```

Docker Compose enables authentication by default, turns off synthetic demo data and binds the published port to loopback. For a local HTTP-only test without a TLS reverse proxy, set `FAREN_COOKIE_SECURE=false` in `.env`. For network access, retain `FAREN_COOKIE_SECURE=true` and terminate HTTPS at a trusted reverse proxy.

Build and start the application:

```bash
docker compose up --build -d
```

Check service health:

```bash
docker compose ps
curl http://127.0.0.1:8000/api/v1/health
```

Stop the service without deleting its named data volume:

```bash
docker compose down
```

The Compose file uses a persistent named volume for the SQLite database, a container health check, loopback-only host port publication, a non-root user and restricted container privileges. For network deployment, keep the service on a private container network behind a trusted TLS reverse proxy, inject the bootstrap password through a secret manager, restrict proxy/network access, keep synthetic demo data disabled and maintain an off-host backup copy. Observation and named-user authentication records remain in the local SQLite database; investigation cases and their event history are stored in PostgreSQL. The application is still intended for a single application instance until authentication/session storage is migrated to a shared service.

## Authentication and roles

Set `FAREN_AUTH_ENABLED=true` to require sign-in for workspace data and write operations. On the first start with an empty account table, configure both `FAREN_BOOTSTRAP_ADMIN_USERNAME` and `FAREN_BOOTSTRAP_ADMIN_PASSWORD`; the bootstrap password must be a unique secret of at least 16 characters. It is hashed with scrypt and is not stored in plaintext. Once an administrator exists, the bootstrap variables can be removed from the environment.

Roles are enforced by the API, not just the interface:
- **Viewer:** read observations, summaries and analytics.
- **Operator:** viewer permissions plus submit observations.
- **Administrator:** operator permissions plus account management and audit-log access.

Sessions use random opaque tokens whose digests are stored in SQLite. Session cookies are HttpOnly, SameSite=Strict and Secure when `FAREN_COOKIE_SECURE=true`. State-changing authenticated requests require a session-bound CSRF token. Login failures are throttled after five failures for the same username/address pair. Deactivating an account revokes its sessions, and the last active administrator cannot be deactivated.

For local development, authentication defaults to disabled and the API operates as a local-development administrator. This mode is intended only for loopback development and must not be exposed to a network. Docker Compose enables authentication by default and fails closed on first startup without bootstrap credentials. Behind HTTPS, keep `FAREN_COOKIE_SECURE=true`.


## Investigation cases and PostgreSQL

FAREN 0.5.0 adds a persistent investigation-case workspace. Docker Compose starts a PostgreSQL 17 service on the private Compose network; PostgreSQL has no published host port. The application creates the case tables and indexes idempotently at startup. Set a unique `FAREN_POSTGRES_PASSWORD` in `.env`; the application receives the connection URL through `FAREN_CASES_DATABASE_URL`. Do not commit `.env` or the database password.

Cases record a generated case number, title, situation summary, region, market, commodity, severity, status, optional due date, optional observation reference, creator, assignee, version and timestamps. A related observation ID is a cross-store reference, not a PostgreSQL foreign key to the SQLite observation table. Case events are stored transactionally in PostgreSQL for creation, updates, status changes, assignment changes and notes.

The API permission model is enforced server-side:

- **Administrator:** read and manage all cases; create and assign cases to active operator or administrator accounts; update status, severity and case details.
- **Operator:** create cases; view cases they created or are assigned; update those cases and add notes; cannot assign or reassign a case.
- **Viewer:** read all cases and event history; cannot create, update, assign or add notes.

Operators cannot retrieve case IDs outside their own/assigned workload; the API returns 404 for those records. Case updates require the current integer `version`. A stale version returns HTTP 409 so the user refreshes rather than overwriting a newer edit. Case events and state changes are committed in the same PostgreSQL transaction. Named-user credentials and sessions continue to be stored in SQLite; case creator/assignee usernames are validated against active FAREN accounts when created or assigned.

Useful endpoints:

- `GET /api/v1/cases` — filtered, paginated case list.
- `POST /api/v1/cases` — create a case (administrator/operator).
- `GET /api/v1/cases/{case_id}` — case detail and event timeline.
- `PATCH /api/v1/cases/{case_id}` — version-checked update.
- `POST /api/v1/cases/{case_id}/notes` — append a case note.

When running the Python app outside Docker Compose, set `FAREN_CASES_DATABASE_URL` to a PostgreSQL URL. Without it, the rest of the workspace remains usable, while case endpoints return HTTP 503 and the case navigation is hidden.

Back up the PostgreSQL case database separately from the SQLite observations/accounts:

```bash
mkdir -p backups
docker compose exec -T postgres pg_dump -U faren -d faren -Fc > backups/faren-cases.dump
```

The dump contains investigation records and notes. Encrypt it, restrict access and store an off-host copy. For a planned restore, stop the application, restore into the PostgreSQL service using `pg_restore`, verify record counts and restart the application. Preserve the SQLite backup as a separate recovery artifact; the two databases are not a single atomic backup set.

## Database backup and recovery

Create a consistent online backup without stopping the running service:

```bash
faren-backup --destination backups/faren-before-maintenance.sqlite3
```

The backup command refuses to overwrite an existing destination and runs SQLite `PRAGMA integrity_check` on the copy. It uses SQLite's online backup API, so committed WAL data is included. Store a second copy outside the host running FAREN and periodically test restoration into a separate environment. A backup is not a recovery plan until restoration has been tested.

The backup utility can be run from a local installation. In Docker Compose, create the backup inside the persistent data volume and copy a second copy off-host:

```bash
docker compose exec faren faren-backup --destination /app/data/backups/faren-before-maintenance.sqlite3
docker compose cp faren:/app/data/backups/faren-before-maintenance.sqlite3 ./faren-before-maintenance.sqlite3
```

To restore a backup from that volume, stop the application first, copy the verified backup over the database file using a one-off container that mounts the same volume, remove stale SQLite WAL/SHM sidecar files, then start FAREN again:

```bash
docker compose stop faren
docker compose run --rm --no-deps --entrypoint sh faren -c 'cp /app/data/backups/faren-before-maintenance.sqlite3 /app/data/faren.sqlite3 && rm -f /app/data/faren.sqlite3-wal /app/data/faren.sqlite3-shm'
docker compose up -d
```

Always verify the restored health endpoint and application records. Keep backups encrypted and access-controlled because they contain operational observations and authentication records.

## Security and limitations

- Request bodies above the configured limit (1 MiB by default) are rejected even when a client streams chunks without a Content-Length header.
- Numeric inputs have explicit bounds; unexpected fields are forbidden.
- SQL queries use bound parameters.
- Browser security headers include a same-origin Content Security Policy, frame restrictions and MIME sniffing protection.
- No CORS origins are enabled by default.
- No credentials, external data integrations, real market feeds or independent source verification are included.
- SQLite is appropriate for a small single-instance workspace, not a substitute for a managed, replicated production data platform.
- Anomaly detection requires a minimum same-market, same-source history and highlights deviations for corroboration; invalid and future-dated observations are excluded. It does not identify a cause.
- Scenario assessment is a bounded deterministic sensitivity calculation, not a forecast.
- No automated shortage forecasts, causal claims or policy recommendations are produced.

See [SECURITY.md](SECURITY.md) for reporting guidance and [CONTRIBUTING.md](CONTRIBUTING.md) for development rules.

## Project status

The repository is an authenticated, single-instance operational prototype with a responsive dashboard, validated API, explainable scoring, historical trend and anomaly review, non-persistent scenario simulation, user/role administration, audit events, SQLite persistence, backup tooling and hardened container packaging. It is ready for deployment into a controlled pilot environment once a host, TLS reverse proxy and secrets process are configured. Operational food-security use still requires approved real-data integrations, independent source validation, model calibration, monitoring and a tested recovery process.
