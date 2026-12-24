# Changelog

All notable changes to FAREN are documented here.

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
