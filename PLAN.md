# FAREN implementation plan

## Product definition

FAREN is a source-aware monitoring workspace for food-availability signals. Its core job is to record comparable observations, explain a transparent risk-priority score and help an operator decide which signals need corroboration. It must not represent synthetic data as real market intelligence or present a heuristic score as a shortage probability.

## Definition of done

- [x] Read and preserve the original repository files and record the starting commit.
- [x] Verify repository ownership, default branch and push permission.
- [x] Establish a remote recovery checkpoint for the original state.
- [x] Document the project purpose, assumptions and prioritised milestones.
- [x] Provide a working responsive dashboard with accessible navigation and data views.
- [x] Implement validated observation creation and query endpoints.
- [x] Persist observations safely with SQLite constraints and parameterised queries.
- [x] Calculate an explainable risk score and expose component contributions.
- [x] Mark synthetic demonstration data and operator-supplied data distinctly.
- [x] Add unit and API tests for scoring, persistence, validation and provenance.
- [x] Add CI for Python 3.11–3.13, dependency checks and test execution.
- [x] Add Docker deployment files and health checks.
- [x] Update README, changelog, environment example and ignore rules.
- [ ] Create and push the requested `backup-before-agent` Git tag (GitHub connector exposes no tag-creation operation; a same-commit checkpoint branch was created instead).
- [ ] Verify a fresh network clone and hosted CI run (the execution environment cannot resolve `github.com`; validate through GitHub after publishing).
- [ ] Deploy to a live environment (no deployment target or hosting credentials are configured).

## Prioritised milestones

1. **Foundation and data integrity:** package structure, configuration, SQLite repository, explicit provenance.
2. **Core domain:** bounded input schema, explainable weighting, deterministic severity thresholds and operational review prompts.
3. **Application experience:** dashboard, filters, priority queue, register, source labels, observation capture and CSV export.
4. **Quality and security:** unit/API tests, request-size bounds, secure response headers, parameterised queries and input validation.
5. **Delivery:** CI, container build, persistent volume, health check, docs and release readiness.

## Decisions and assumptions

- Use FastAPI and SQLite to keep the first deployment straightforward and inspectable.
- Use a same-origin static frontend with no remote JavaScript or font dependencies.
- Provide synthetic sample observations to make the first-run interface demonstrable; label them in the API and UI.
- Treat operator-entered data as attributed but unverified.
- Use deterministic thresholds as an initial triage aid; do not imply statistical calibration or predictive accuracy.
- Do not introduce real-world feeds, authentication providers, hosted resources or new costs without an existing integration and explicit operational requirements.
