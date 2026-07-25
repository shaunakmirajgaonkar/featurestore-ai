# Changelog

All notable changes to this project are documented in this file.

## [1.0.0] - 2026-07-25

### Added
- Feature groups with versioned schemas — every schema change creates a new
  immutable version
- Offline store: full historical record of every feature value with its
  event timestamp
- Online store: latest value per entity, for low-latency inference lookups
- Schema validation on every write (type, nullability, min/max range);
  invalid records are rejected and logged with the exact reason, not
  silently stored
- Point-in-time correct retrieval for training set generation — verified to
  return the value that was actually true as of a given cutoff timestamp,
  never a future-leaked value
- Training/serving skew detection — compares offline vs. online feature
  distributions per numeric feature and flags drift; verified detecting a
  deliberately-injected 37% skew while correctly leaving unshifted features
  alone
- `seed_demo.py` — generates a realistic `user_features` group with 200+
  historical records (including intentionally invalid ones) and skewed live
  data for immediate demonstration
- Live dashboard (`/dashboard`) with 5 tabs: Overview, Feature Groups,
  Versions & Ingest, Serving (online + point-in-time offline lookup
  playground), Quality (skew monitor)

### Fixed
- Renamed the `schema` field on request models to `feature_schema` (with a
  `schema` JSON alias preserved for API compatibility) to resolve a Pydantic
  warning caused by shadowing `BaseModel`'s own `schema` attribute
