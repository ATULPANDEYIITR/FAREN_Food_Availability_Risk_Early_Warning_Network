# Contributing

1. Use Python 3.11 or newer.
2. Create and activate a virtual environment.
3. Install dependencies with `python -m pip install -e ".[test]"`.
4. Run `python -m compileall -q src main.py tests` and `python -m pytest -q` before opening a pull request.
5. Keep risk-score weights, thresholds, validation rules, and provenance behaviour covered by tests and documented when changed.
6. Do not add real-world food availability claims or forecasts without source attribution, date context, and a validation method.

Use focused commits with clear messages. Do not commit secrets, local database files, or private datasets.
