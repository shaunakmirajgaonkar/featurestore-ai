# FeatureStore AI

A 100% local feature management platform: feature engineering, storage,
versioning, validation, and serving for ML systems. No cloud dependency.

## Features

- **Feature groups with versioning** — named, keyed collections of features
  (e.g. `user_features` keyed by `user_id`); every schema change creates a
  new immutable version
- **Offline store** — full historical record of every feature value with its
  event timestamp, supporting **point-in-time correct retrieval** for
  training set generation (never leaks future data into a training example)
- **Online store** — latest value per entity, for fast single-key lookup at
  inference time
- **Validation** — every write is checked against the feature group's schema
  (type, nullability, min/max range); invalid records are rejected and
  logged with the exact reason, not silently stored
- **Training/serving skew detection** — compares the statistical profile
  (mean) of offline vs. online values for each numeric feature and flags
  drift, so you catch the case where production data has quietly diverged
  from what the model was trained on
- **Live dashboard**: overview metrics, feature group registry, version
  history, ingestion with validation feedback, online + offline serving
  playground, and a quality/skew monitor

## 1. Install

```bash
cd featurestore-ai
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Run the platform

```bash
cd app
python3 main.py
```

- API base: `http://localhost:8300`
- Dashboard: `http://localhost:8300/dashboard`
- OpenAPI docs: `http://localhost:8300/docs`

## 3. Seed demo data (recommended for first run)

In a second terminal (same venv):

```bash
cd app
python3 seed_demo.py
```

This creates a `user_features` feature group and backfills it with 200
historical records (including some intentionally invalid ones, to show
validation rejecting them) plus 60 live online records with a deliberately
shifted distribution on one feature (to demonstrate the skew detector).

## 4. Walkthrough

1. **Feature groups tab** → see `user_features`, or create your own with a
   JSON schema like:
   ```json
   {"age": {"type": "int", "nullable": false, "min": 0, "max": 120}}
   ```
2. **Versions & ingest tab** → select the group, ingest a record (JSON
   values matching the schema) and see it accepted or rejected with the
   exact validation error.
3. **Serving tab**:
   - **Online lookup** — fetch the latest feature values for one or more
     entity IDs (what a real-time inference service would call).
   - **Point-in-time training set** — fetch feature values as of a past
     date, for building a leakage-free training set.
4. **Quality tab** → see the skew between offline (training) and online
   (serving) distributions per feature, plus validation rejection rate and
   online freshness.

## Notes on "100% local"

- No external network calls at all — everything is self-contained Python +
  SQLite.
- Dashboard static assets (Chart.js, Tabler icons) load from CDN by default
  for convenience; swap for local copies in `templates/dashboard.html` if you
  need a fully air-gapped setup.
- All feature groups, versions, offline/online data, and logs live in
  `data/featurestore.db` (SQLite) — delete it to reset everything.
