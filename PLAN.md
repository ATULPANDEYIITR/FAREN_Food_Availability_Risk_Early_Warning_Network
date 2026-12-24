# FAREN implementation plan

## Product definition

FAREN is a source-aware monitoring workspace for food-availability signals. Its core job is to record comparable observations, explain a transparent risk-priority score and help an operator decide which signals need corroboration. It must not represent synthetic data as real market intelligence or present a heuristic score as a shortage probability.

## Definition of done

- [x] Inspect the starting repository, read existing files and record the original commit.
- [x] Verify repository ownership, default branch and push permission.
- [x] Preserve the original state on a remote checkpoint branch.
- [x] Define the product scope and prioritised milestones.
- [x] Implement a responsive dashboard and versioned API.
- [x] Implement bounded observation validation and durable SQLite persistence.
- [x] Implement explainable risk scoring with component contributions and review suggestions.
- [x] Distinguish synthetic demo records from operator-submitted records.
- [x] Add unit, storage and API integration tests.
- [x] Add GitHub Actions CI for Python 3.11, 3.12 and 3.13, JavaScript syntax, tests and package checks.
- [x] Add Docker and Compose deployment configuration with a persistent volume and health check.
- [x] Update README, changelog, environment example, ignore rules and security/contribution guidance.
- [x] Verify hosted GitHub Actions matrix success on all three Python versions, including Node syntax and `pip check`.
- [x] Add UTC daily/weekly risk trend analytics over recorded observations.
- [x] Add robust median/MAD anomaly review with a minimum same-series history requirement.
- [x] Add bounded, non-persistent scenario sensitivity analysis.
- [x] Enforce request body limits across declared and streamed/chunked request bodies.
- [x] Add dashboard views for trends, anomaly review and scenario comparison.
- [x] Add tests for advanced analytics, scenario safety, chunked request limits and empty database state.
- [x] Add CI container image build and API/dashboard smoke test.
- [ ] Create and push the requested `backup-before-agent` Git tag. The connected GitHub interface has no tag-creation action; the exact original commit is preserved on a remote branch of that name instead.
- [ ] Perform a fresh network clone from GitHub and run the README procedure from that clone. Direct clone access is blocked in this execution environment by DNS resolution failure for `github.com`; GitHub Actions did successfully check out and test the pushed repository.
- [ ] Build and run the Docker image locally. Docker CLI is unavailable in this execution environment.
- [ ] Deploy to a live host. No Vercel teams/projects or configured deployment target are accessible, and no hosting credentials/configuration are present. No paid resource was created.

## Prioritised milestones

1. **Foundation and data integrity:** complete for the SQLite prototype; production database and operational access controls remain future work.
2. **Core domain:** explainable scoring, historical trends, robust anomaly screening and scenario sensitivity analysis are implemented.
3. **Application experience:** dashboard, filters, priority queue, register, source labels, observation capture, CSV export and advanced analytics tools are implemented.
4. **Quality and security:** unit/API tests, streamed request-size bounds, response headers, parameterised queries, input validation and dependency audit are implemented.
5. **Delivery:** CI and container configuration are implemented; live deployment, image build validation and production operations remain pending.

## Decisions and assumptions

- Use FastAPI and SQLite to keep the first deployment straightforward and inspectable.
- Use a same-origin static frontend with no remote JavaScript or font dependencies.
- Provide synthetic sample observations for first-run demonstration; label them in the API and UI.
- Treat operator-entered data as attributed but unverified.
- Use deterministic thresholds as an initial triage aid; do not imply statistical calibration or predictive accuracy.
- Do not introduce live feeds, authentication providers, hosted resources or new costs without an existing integration and explicit operational requirements.
- Public production use requires identity/access management, verified source integrations, source validation, model calibration, backups, monitoring and operational governance.
