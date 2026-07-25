# Contributing to FeatureStore AI

Thanks for your interest in improving this project. Contributions of any
size — new validators, additional store backends, dashboard improvements, or
bug fixes — are welcome.

## Getting started

1. Fork the repo and clone your fork
2. Create a virtual environment and install dependencies:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```
3. Run the platform:
   ```bash
   cd app
   python3 main.py
   ```
4. In a second terminal, seed demo data:
   ```bash
   cd app
   python3 seed_demo.py
   ```

## Making changes

- **Validation** lives in `validate_values()` in `app/main.py` — it checks
  type, nullability, and min/max range against the feature group's schema.
  Extend this if you add new constraint types.
- **Point-in-time correctness** is implemented in `get_training_set()` —
  it selects the most recent offline record with `event_ts <= as_of_ts`.
  If you touch this logic, keep it strict: a training set must never be able
  to see a value from after its cutoff.
- **Skew detection** in `feature_quality()` currently compares means only —
  contributions adding stdev-based or distributional (e.g. KS-test) skew
  detection are welcome.
- If you touch the dashboard, keep `static/dashboard.css` and
  `static/dashboard.js` framework-free — no build step, by design.
- Update `README.md` if you change setup steps, endpoints, or schema format.

## Submitting a pull request

1. Push your branch and open a PR against `main`.
2. Describe what changed and why, and how you tested it — ideally with a
   concrete example (a schema, some ingested records, and the resulting
   validation/quality output).
3. Be responsive to review feedback.

## Reporting bugs

Open an issue with:
- What you expected to happen vs. what actually happened
- The feature group schema and the values you tried to ingest, if relevant
- Whether the issue is in versioning, validation, online serving, offline
  (point-in-time) serving, or quality monitoring specifically

## Code of conduct

By participating, you agree to abide by the project's
[Code of Conduct](CODE_OF_CONDUCT.md).
