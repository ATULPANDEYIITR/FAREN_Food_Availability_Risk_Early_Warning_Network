# Changelog

All notable changes to FAREN are documented here.

## [0.5.0] - 2026-12-26

### Added
- PostgreSQL-backed investigation cases with generated case references, severity, lifecycle status, due dates and optional observation references.
- Durable PostgreSQL case timelines for case creation, updates, status/assignment changes and investigation notes.
- Case API for filtered/paginated listing, case detail, version-checked updates and note creation.
- Server-side role and row-level case access: administrators manage/assign all cases, operators work only their created/assigned workload, and viewers are read-only.
- Optimistic version checks that reject stale case updates with HTTP 409.
- Docker Compose PostgreSQL 17 service with a persistent named volume, private networking and health-gated application startup.
- PostgreSQL integration tests in the Python CI matrix and a container smoke flow for case creation/history.

### Changed
- Version updated to 0.5.0.
- Runtime dependencies now include Psycopg 3.
- Dashboard adds the investigation case list, create form, assignment controls, case history and notes.
- README and progress log document PostgreSQL case storage, permissions, backup and recovery.

## [0.4.0] - 2026-12-26

### Added
- Optional persistent account authentication using salted scrypt password hashes and opaque, revocable server-side sessions.
- Admin, operator and viewer API permissions, CSRF protection for authenticated mutations and database-backed login throttling.
- Login/logout, observation and account lifecycle audit events with administrator-only retrieval.
- Administrator bootstrap for an empty authenticated database and a last-active-administrator safeguard.
- Dashboard sign-in, account management, user activation/deactivation, password change/reset and audit review.
- Session-bound CSRF protection, constant-cost verification for unknown usernames, fixed scrypt verification parameters and fail-closed bootstrap configuration.
- SQLite online backup command with overwrite protection and post-copy integrity verification.
- Docker Compose authentication defaults and session/cookie/request-size configuration.

### Changed
- Version updated to 0.4.0.
- SQLite schema extended additively for users, sessions, audit events and login throttling.
- README, security policy and progress log updated for authenticated deployment and recovery procedures.

## [0.3.0] - 2026-12-26

### Added
- Server-side observation pagination with stable ordering, total counts and has-more metadata.
- Parameterised substring search across region, market, commodity and source attribution, exposed in the dashboard.
- Previous / Next dashboard navigation that retrieves only the selected page.
- Exact SQL provenance counts and distinct filter options without loading full observation rows.
- Explicit analysis-window metadata when summary, trend or anomaly requests reach the 10,000-record processing limit.
- Regression tests for pagination, search, provenance totals and validation-response data minimisation.

### Changed
- Health and options endpoints now use lightweight database aggregates.
- Validation errors no longer echo submitted input values or validation context.
- Historical trend scoring reuses computed assessments rather than calculating each record twice.
- README API and operational notes updated for paginated search and bounded analytics.

## [0.2.0] - 2026-12-24

### Added
- Historical daily and weekly risk trend aggregation with UTC bucketing.
- Source-specific median / median absolute deviation anomaly review with a five-observation minimum baseline, zero-variance materiality guard, and invalid/future timestamp exclusion.
- Non-persistent, bounded what-if scenario assessment with risk-level and component-contribution deltas.
- ASGI request-body byte limits that protect against chunked payloads without Content-Length.
- Advanced dashboard panels for historical trends, anomalies and a scenario lab.
- Tests for trend aggregation, source-separated anomaly baselines, scenario safety, streamed request limits and empty-database behaviour.
- Container build and runtime smoke verification in GitHub Actions.

### Changed
- Version updated to 0.2.0.

## [0.1.0] - 2026-12-24

### Added
- Responsive, accessible dashboard for food availability indicators.
- Explainable 0–100 risk scoring with five weighted components and review suggestions.
- Validated FastAPI endpoints for health, options, observations, alerts and summaries.
- SQLite persistence with constraints, indexes, parameterised statements and synthetic demo seeding.
- Operator observation capture and CSV export in the browser.
- Source provenance labels that distinguish synthetic examples from operator submissions.
- Python unit and API tests, GitHub Actions CI, Dockerfile and Docker Compose configuration.
- Project plan, progress log, security guidance and full setup/API/deployment documentation.

### Notes
- The included demonstration records are synthetic and are not evidence of actual food availability.
- The application does not include authentication, a live data provider, independent verification or trained forecasting.
