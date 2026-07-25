# Run instructions

## 1. Install dependencies

```bash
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

This creates a `user_features` feature group with 200+ historical records
(including some intentionally invalid ones, to show validation rejecting
them) and 60 live records with a deliberately shifted distribution on one
feature (to demonstrate skew detection).

## 4. Basic workflow

1. **Feature groups tab** → see `user_features`, or create your own with a
   JSON schema, e.g.:
   ```json
   {"age": {"type": "int", "nullable": false, "min": 0, "max": 120}}
   ```
2. **Versions & ingest tab** → select the group, ingest a record and see it
   accepted or rejected with the exact validation error.
3. **Serving tab**:
   - Online lookup — latest values for one or more entity IDs.
   - Point-in-time training set — values as of a past date, for a
     leakage-free training set.
4. **Quality tab** → skew between offline and online distributions per
   feature, validation rejection rate, and online freshness.

## Troubleshooting

- **`address already in use`** — a previous instance is still running. Find
  and stop it: `lsof -i :8300` then `kill -9 <PID>`.
- **Entity not found on lookup** — double-check the exact entity ID spelling;
  a common cause is a typo (e.g. `ser_005` instead of `user_005`).
- **Point-in-time lookup returns "no record before this date"** — the
  as-of date is earlier than any ingested record for that entity; try a more
  recent date or check the feature group's earliest `event_ts`.
- **Data disappeared after re-unzipping** — all feature data lives in
  `data/featurestore.db`. Unzipping a fresh copy instead of updating an
  existing folder starts from an empty database.
