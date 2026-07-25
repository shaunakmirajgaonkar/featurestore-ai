"""
FeatureStore AI
================
A 100% local feature management platform: feature engineering, storage,
versioning, validation, and serving for ML systems. No cloud dependency —
SQLite backs both the offline (training) store and a persisted online
(serving) store.

Core concepts
-------------
- **Feature group**: a named collection of related features computed from
  the same entity (e.g. "user_features" keyed by user_id), with its own
  versioned schema and transform function.
- **Feature definition version**: every schema/transform change creates a
  new immutable version — consumers can pin to a version.
- **Offline store**: full historical record of every computed feature value
  with its event timestamp — supports point-in-time correct retrieval for
  training set generation (no future leakage).
- **Online store**: latest value per entity per feature group — supports
  fast single-key lookup for real-time inference.
- **Validation**: schema checks (type, nullability, range) run on every
  write; failed rows are rejected and logged, not silently stored.
- **Training/serving skew detection**: compares the statistical profile of
  offline (training) values against online (serving) values for the same
  feature and flags drift.
"""

import json
import sqlite3
import statistics
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "featurestore.db"


# --------------------------------------------------------------------------
# SQLite storage
# --------------------------------------------------------------------------
def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS feature_groups (
            id TEXT PRIMARY KEY,
            name TEXT UNIQUE,
            entity_key TEXT,
            description TEXT,
            created_at REAL
        );

        CREATE TABLE IF NOT EXISTS feature_group_versions (
            id TEXT PRIMARY KEY,
            feature_group_id TEXT,
            version_num INTEGER,
            schema_json TEXT,
            transform_code TEXT,
            created_at REAL,
            commit_message TEXT
        );

        CREATE TABLE IF NOT EXISTS offline_store (
            id TEXT PRIMARY KEY,
            feature_group_id TEXT,
            version_id TEXT,
            entity_id TEXT,
            values_json TEXT,
            event_ts REAL,
            ingested_at REAL
        );

        CREATE TABLE IF NOT EXISTS online_store (
            feature_group_id TEXT,
            entity_id TEXT,
            values_json TEXT,
            event_ts REAL,
            updated_at REAL,
            PRIMARY KEY (feature_group_id, entity_id)
        );

        CREATE TABLE IF NOT EXISTS validation_log (
            id TEXT PRIMARY KEY,
            feature_group_id TEXT,
            entity_id TEXT,
            ts REAL,
            status TEXT,
            errors_json TEXT
        );

        CREATE TABLE IF NOT EXISTS serving_log (
            id TEXT PRIMARY KEY,
            feature_group_id TEXT,
            entity_id TEXT,
            ts REAL,
            latency_ms REAL,
            found INTEGER
        );
        """
    )
    conn.commit()
    conn.close()


# --------------------------------------------------------------------------
# Schema / validation
# --------------------------------------------------------------------------
# schema_json shape: {"feature_name": {"type": "float|int|string|bool", "nullable": bool,
#                                       "min": optional, "max": optional}}

def validate_values(schema: Dict[str, dict], values: Dict[str, Any]) -> List[str]:
    errors = []
    for feat_name, spec in schema.items():
        if feat_name not in values:
            if not spec.get("nullable", False):
                errors.append(f"missing required feature '{feat_name}'")
            continue
        val = values[feat_name]
        if val is None:
            if not spec.get("nullable", False):
                errors.append(f"'{feat_name}' is null but not nullable")
            continue

        expected_type = spec.get("type", "float")
        type_ok = (
            (expected_type == "float" and isinstance(val, (int, float))) or
            (expected_type == "int" and isinstance(val, int)) or
            (expected_type == "string" and isinstance(val, str)) or
            (expected_type == "bool" and isinstance(val, bool))
        )
        if not type_ok:
            errors.append(f"'{feat_name}' expected type {expected_type}, got {type(val).__name__}")
            continue

        if expected_type in ("float", "int"):
            if "min" in spec and val < spec["min"]:
                errors.append(f"'{feat_name}'={val} below min {spec['min']}")
            if "max" in spec and val > spec["max"]:
                errors.append(f"'{feat_name}'={val} above max {spec['max']}")

    unknown = [k for k in values if k not in schema]
    if unknown:
        errors.append(f"unknown features not in schema: {', '.join(unknown)}")

    return errors


# --------------------------------------------------------------------------
# App lifespan
# --------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="FeatureStore AI", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

STATIC_DIR = BASE_DIR / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# --------------------------------------------------------------------------
# Schemas
# --------------------------------------------------------------------------
class FeatureGroupCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    name: str
    entity_key: str
    description: str = ""
    feature_schema: Dict[str, dict] = Field(alias="schema")
    transform_code: str = ""
    commit_message: str = "Initial version"


class VersionCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    feature_schema: Dict[str, dict] = Field(alias="schema")
    transform_code: str = ""
    commit_message: str


class IngestRequest(BaseModel):
    entity_id: str
    values: Dict[str, Any]
    event_ts: Optional[float] = None
    version_id: Optional[str] = None  # defaults to latest version


class BatchIngestRequest(BaseModel):
    records: List[IngestRequest]


class GetOnlineFeaturesRequest(BaseModel):
    feature_group: str
    entity_ids: List[str]


class GetTrainingSetRequest(BaseModel):
    feature_group: str
    entity_ids: List[str]
    as_of_ts: Optional[float] = None  # point-in-time cutoff; None = now


# --------------------------------------------------------------------------
# Feature group CRUD + versioning
# --------------------------------------------------------------------------
@app.post("/api/feature-groups")
async def create_feature_group(fg: FeatureGroupCreate):
    conn = get_db()
    existing = conn.execute("SELECT id FROM feature_groups WHERE name=?", (fg.name,)).fetchone()
    if existing:
        conn.close()
        raise HTTPException(status_code=409, detail=f"Feature group '{fg.name}' already exists")

    fg_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO feature_groups (id, name, entity_key, description, created_at) VALUES (?, ?, ?, ?, ?)",
        (fg_id, fg.name, fg.entity_key, fg.description, time.time()),
    )
    version_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO feature_group_versions (id, feature_group_id, version_num, schema_json, transform_code,
           created_at, commit_message) VALUES (?, ?, 1, ?, ?, ?, ?)""",
        (version_id, fg_id, json.dumps(fg.feature_schema), fg.transform_code, time.time(), fg.commit_message),
    )
    conn.commit()
    conn.close()
    return {"feature_group_id": fg_id, "version_id": version_id, "version_num": 1}


@app.get("/api/feature-groups")
async def list_feature_groups():
    conn = get_db()
    groups = conn.execute("SELECT * FROM feature_groups ORDER BY created_at DESC").fetchall()
    out = []
    for g in groups:
        latest = conn.execute(
            "SELECT * FROM feature_group_versions WHERE feature_group_id=? ORDER BY version_num DESC LIMIT 1", (g["id"],)
        ).fetchone()
        version_count = conn.execute(
            "SELECT COUNT(*) c FROM feature_group_versions WHERE feature_group_id=?", (g["id"],)
        ).fetchone()["c"]
        online_count = conn.execute(
            "SELECT COUNT(*) c FROM online_store WHERE feature_group_id=?", (g["id"],)
        ).fetchone()["c"]
        offline_count = conn.execute(
            "SELECT COUNT(*) c FROM offline_store WHERE feature_group_id=?", (g["id"],)
        ).fetchone()["c"]
        out.append({
            "id": g["id"], "name": g["name"], "entity_key": g["entity_key"],
            "description": g["description"], "created_at": g["created_at"],
            "version_count": version_count,
            "latest_version": dict(latest) if latest else None,
            "online_entity_count": online_count,
            "offline_record_count": offline_count,
        })
    conn.close()
    return out


@app.get("/api/feature-groups/{fg_id}/versions")
async def list_versions(fg_id: str):
    conn = get_db()
    versions = conn.execute(
        "SELECT * FROM feature_group_versions WHERE feature_group_id=? ORDER BY version_num ASC", (fg_id,)
    ).fetchall()
    conn.close()
    return [dict(v) for v in versions]


@app.post("/api/feature-groups/{fg_id}/versions")
async def create_version(fg_id: str, v: VersionCreate):
    conn = get_db()
    fg = conn.execute("SELECT * FROM feature_groups WHERE id=?", (fg_id,)).fetchone()
    if not fg:
        conn.close()
        raise HTTPException(status_code=404, detail="Feature group not found")

    latest = conn.execute(
        "SELECT * FROM feature_group_versions WHERE feature_group_id=? ORDER BY version_num DESC LIMIT 1", (fg_id,)
    ).fetchone()
    next_num = (latest["version_num"] + 1) if latest else 1

    version_id = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO feature_group_versions (id, feature_group_id, version_num, schema_json, transform_code,
           created_at, commit_message) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (version_id, fg_id, next_num, json.dumps(v.feature_schema), v.transform_code, time.time(), v.commit_message),
    )
    conn.commit()
    conn.close()
    return {"version_id": version_id, "version_num": next_num}


def _latest_version(conn: sqlite3.Connection, fg_id: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM feature_group_versions WHERE feature_group_id=? ORDER BY version_num DESC LIMIT 1", (fg_id,)
    ).fetchone()


# --------------------------------------------------------------------------
# Ingestion — writes to both offline (historical) and online (latest) stores
# --------------------------------------------------------------------------
def _ingest_one(conn: sqlite3.Connection, fg_id: str, req: IngestRequest) -> dict:
    version = None
    if req.version_id:
        version = conn.execute("SELECT * FROM feature_group_versions WHERE id=?", (req.version_id,)).fetchone()
    else:
        version = _latest_version(conn, fg_id)
    if not version:
        raise HTTPException(status_code=404, detail="No version found for this feature group")

    schema = json.loads(version["schema_json"])
    errors = validate_values(schema, req.values)
    event_ts = req.event_ts or time.time()
    status = "ok" if not errors else "rejected"

    conn.execute(
        "INSERT INTO validation_log (id, feature_group_id, entity_id, ts, status, errors_json) VALUES (?, ?, ?, ?, ?, ?)",
        (str(uuid.uuid4()), fg_id, req.entity_id, time.time(), status, json.dumps(errors)),
    )

    if errors:
        return {"entity_id": req.entity_id, "status": "rejected", "errors": errors}

    conn.execute(
        """INSERT INTO offline_store (id, feature_group_id, version_id, entity_id, values_json, event_ts, ingested_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (str(uuid.uuid4()), fg_id, version["id"], req.entity_id, json.dumps(req.values), event_ts, time.time()),
    )

    existing_online = conn.execute(
        "SELECT event_ts FROM online_store WHERE feature_group_id=? AND entity_id=?", (fg_id, req.entity_id)
    ).fetchone()
    if not existing_online or event_ts >= existing_online["event_ts"]:
        conn.execute(
            """INSERT INTO online_store (feature_group_id, entity_id, values_json, event_ts, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(feature_group_id, entity_id) DO UPDATE SET
                 values_json=excluded.values_json, event_ts=excluded.event_ts, updated_at=excluded.updated_at""",
            (fg_id, req.entity_id, json.dumps(req.values), event_ts, time.time()),
        )

    return {"entity_id": req.entity_id, "status": "ok"}


@app.post("/api/feature-groups/{fg_id}/ingest")
async def ingest(fg_id: str, req: IngestRequest):
    conn = get_db()
    fg = conn.execute("SELECT id FROM feature_groups WHERE id=?", (fg_id,)).fetchone()
    if not fg:
        conn.close()
        raise HTTPException(status_code=404, detail="Feature group not found")
    result = _ingest_one(conn, fg_id, req)
    conn.commit()
    conn.close()
    return result


@app.post("/api/feature-groups/{fg_id}/ingest-batch")
async def ingest_batch(fg_id: str, batch: BatchIngestRequest):
    conn = get_db()
    fg = conn.execute("SELECT id FROM feature_groups WHERE id=?", (fg_id,)).fetchone()
    if not fg:
        conn.close()
        raise HTTPException(status_code=404, detail="Feature group not found")
    results = [_ingest_one(conn, fg_id, r) for r in batch.records]
    conn.commit()
    conn.close()
    ok = sum(1 for r in results if r["status"] == "ok")
    return {"total": len(results), "accepted": ok, "rejected": len(results) - ok, "results": results}


# --------------------------------------------------------------------------
# Serving — online (low-latency point lookup) + offline (point-in-time training set)
# --------------------------------------------------------------------------
@app.post("/api/serving/online")
async def get_online_features(req: GetOnlineFeaturesRequest):
    conn = get_db()
    fg = conn.execute("SELECT * FROM feature_groups WHERE name=?", (req.feature_group,)).fetchone()
    if not fg:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Feature group '{req.feature_group}' not found")

    out = {}
    for entity_id in req.entity_ids:
        start = time.time()
        row = conn.execute(
            "SELECT * FROM online_store WHERE feature_group_id=? AND entity_id=?", (fg["id"], entity_id)
        ).fetchone()
        latency_ms = (time.time() - start) * 1000
        found = row is not None
        conn.execute(
            "INSERT INTO serving_log (id, feature_group_id, entity_id, ts, latency_ms, found) VALUES (?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), fg["id"], entity_id, time.time(), latency_ms, int(found)),
        )
        out[entity_id] = {
            "values": json.loads(row["values_json"]) if row else None,
            "event_ts": row["event_ts"] if row else None,
            "found": found,
        }
    conn.commit()
    conn.close()
    return out


@app.post("/api/serving/offline")
async def get_training_set(req: GetTrainingSetRequest):
    """
    Point-in-time correct retrieval: for each entity, returns the feature
    values as they were known at `as_of_ts` (the most recent offline record
    with event_ts <= as_of_ts) — never a value from the future relative to
    that cutoff, which is the classic training/serving leakage bug this
    guards against.
    """
    conn = get_db()
    fg = conn.execute("SELECT * FROM feature_groups WHERE name=?", (req.feature_group,)).fetchone()
    if not fg:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Feature group '{req.feature_group}' not found")

    cutoff = req.as_of_ts if req.as_of_ts is not None else time.time()
    out = {}
    for entity_id in req.entity_ids:
        row = conn.execute(
            """SELECT * FROM offline_store WHERE feature_group_id=? AND entity_id=? AND event_ts <= ?
               ORDER BY event_ts DESC LIMIT 1""",
            (fg["id"], entity_id, cutoff),
        ).fetchone()
        out[entity_id] = {
            "values": json.loads(row["values_json"]) if row else None,
            "event_ts": row["event_ts"] if row else None,
            "found": row is not None,
        }
    conn.close()
    return {"as_of_ts": cutoff, "features": out}


# --------------------------------------------------------------------------
# Quality monitoring — training/serving skew + freshness
# --------------------------------------------------------------------------
@app.get("/api/feature-groups/{fg_id}/quality")
async def feature_quality(fg_id: str):
    conn = get_db()
    fg = conn.execute("SELECT * FROM feature_groups WHERE id=?", (fg_id,)).fetchone()
    if not fg:
        conn.close()
        raise HTTPException(status_code=404, detail="Feature group not found")

    version = _latest_version(conn, fg_id)
    schema = json.loads(version["schema_json"]) if version else {}

    offline_rows = conn.execute(
        "SELECT values_json FROM offline_store WHERE feature_group_id=? ORDER BY ingested_at DESC LIMIT 500",
        (fg_id,),
    ).fetchall()
    online_rows = conn.execute(
        "SELECT values_json FROM online_store WHERE feature_group_id=?", (fg_id,)
    ).fetchall()

    offline_vals = [json.loads(r["values_json"]) for r in offline_rows]
    online_vals = [json.loads(r["values_json"]) for r in online_rows]

    per_feature = {}
    for feat_name, spec in schema.items():
        if spec.get("type") not in ("float", "int"):
            continue
        off = [v[feat_name] for v in offline_vals if feat_name in v and v[feat_name] is not None]
        onl = [v[feat_name] for v in online_vals if feat_name in v and v[feat_name] is not None]
        entry = {"offline_mean": None, "online_mean": None, "skew_pct": None, "offline_count": len(off), "online_count": len(onl)}
        if off:
            entry["offline_mean"] = round(statistics.mean(off), 4)
            entry["offline_stdev"] = round(statistics.pstdev(off), 4) if len(off) > 1 else 0.0
        if onl:
            entry["online_mean"] = round(statistics.mean(onl), 4)
        if entry["offline_mean"] not in (None, 0) and entry["online_mean"] is not None:
            entry["skew_pct"] = round(abs(entry["online_mean"] - entry["offline_mean"]) / abs(entry["offline_mean"]) * 100, 2)
        per_feature[feat_name] = entry

    total_validations = conn.execute(
        "SELECT COUNT(*) c FROM validation_log WHERE feature_group_id=?", (fg_id,)
    ).fetchone()["c"]
    rejected = conn.execute(
        "SELECT COUNT(*) c FROM validation_log WHERE feature_group_id=? AND status='rejected'", (fg_id,)
    ).fetchone()["c"]

    recent_online = conn.execute(
        "SELECT MAX(updated_at) m FROM online_store WHERE feature_group_id=?", (fg_id,)
    ).fetchone()["m"]
    freshness_seconds = (time.time() - recent_online) if recent_online else None

    conn.close()
    return {
        "per_feature": per_feature,
        "validation": {
            "total": total_validations, "rejected": rejected,
            "rejection_rate": round(rejected / total_validations, 4) if total_validations else 0,
        },
        "freshness_seconds": round(freshness_seconds, 1) if freshness_seconds is not None else None,
    }


@app.get("/api/feature-groups/{fg_id}/validation-log")
async def validation_log(fg_id: str, limit: int = 50):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM validation_log WHERE feature_group_id=? ORDER BY ts DESC LIMIT ?", (fg_id, limit)
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["errors"] = json.loads(d.pop("errors_json"))
        out.append(d)
    return out


# --------------------------------------------------------------------------
# Dashboard overview
# --------------------------------------------------------------------------
@app.get("/api/dashboard/overview")
async def dashboard_overview():
    conn = get_db()
    total_groups = conn.execute("SELECT COUNT(*) c FROM feature_groups").fetchone()["c"]
    total_offline = conn.execute("SELECT COUNT(*) c FROM offline_store").fetchone()["c"]
    total_online = conn.execute("SELECT COUNT(*) c FROM online_store").fetchone()["c"]
    total_validations = conn.execute("SELECT COUNT(*) c FROM validation_log").fetchone()["c"]
    total_rejected = conn.execute("SELECT COUNT(*) c FROM validation_log WHERE status='rejected'").fetchone()["c"]

    avg_serving_latency = conn.execute("SELECT AVG(latency_ms) a FROM serving_log").fetchone()["a"]

    recent_serving = conn.execute(
        "SELECT * FROM serving_log ORDER BY ts DESC LIMIT 30"
    ).fetchall()

    per_group = conn.execute(
        """SELECT fg.id, fg.name,
                  (SELECT COUNT(*) FROM offline_store o WHERE o.feature_group_id = fg.id) as offline_count,
                  (SELECT COUNT(*) FROM online_store os WHERE os.feature_group_id = fg.id) as online_count,
                  (SELECT COUNT(*) FROM validation_log v WHERE v.feature_group_id = fg.id AND v.status='rejected') as rejected_count
           FROM feature_groups fg ORDER BY fg.created_at DESC"""
    ).fetchall()
    conn.close()

    return {
        "totals": {
            "feature_groups": total_groups,
            "offline_records": total_offline,
            "online_entities": total_online,
            "validations": total_validations,
            "rejected": total_rejected,
            "rejection_rate": round(total_rejected / total_validations, 4) if total_validations else 0,
            "avg_serving_latency_ms": round(avg_serving_latency, 3) if avg_serving_latency else None,
        },
        "recent_serving": [dict(r) for r in recent_serving],
        "per_group": [dict(r) for r in per_group],
    }


@app.get("/dashboard")
async def dashboard():
    return FileResponse(str(BASE_DIR / "templates" / "dashboard.html"))


@app.get("/")
async def root():
    return JSONResponse({"service": "FeatureStore AI", "dashboard": "/dashboard", "docs": "/docs"})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8300, reload=True)
