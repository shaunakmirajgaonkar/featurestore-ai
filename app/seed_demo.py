"""
Seed script for FeatureStore AI — creates a sample "user_features" feature
group and populates it with realistic historical (offline) and live (online)
data, including a deliberate slice of invalid records (to show validation
rejecting them) and a deliberate skew between offline and online
distributions (to show the quality monitor catching it).

Usage:
    python seed_demo.py
"""

import random
import time

import httpx

GATEWAY = "http://localhost:8300"


def main():
    client = httpx.Client(timeout=10.0)

    print("Creating feature group 'user_features'...")
    resp = client.post(f"{GATEWAY}/api/feature-groups", json={
        "name": "user_features",
        "entity_key": "user_id",
        "description": "Core user behavioral features for churn/recommendation models",
        "schema": {
            "days_since_signup": {"type": "int", "nullable": False, "min": 0, "max": 5000},
            "avg_session_minutes": {"type": "float", "nullable": False, "min": 0, "max": 600},
            "purchase_count_30d": {"type": "int", "nullable": False, "min": 0, "max": 1000},
            "is_premium": {"type": "bool", "nullable": False},
        },
        "transform_code": (
            "# example transform (illustrative, not executed by the platform):\n"
            "# days_since_signup = (event_ts - user.signup_ts) / 86400\n"
            "# avg_session_minutes = mean(session.duration for session in last_30d_sessions)\n"
            "# purchase_count_30d = count(orders in last_30d)\n"
            "# is_premium = user.subscription_tier == 'premium'"
        ),
        "commit_message": "Initial schema",
    })
    resp.raise_for_status()
    fg_id = resp.json()["feature_group_id"]
    print(f"  created feature_group_id={fg_id}")

    print("Backfilling offline store with 200 historical records (90 days of history)...")
    now = time.time()
    records = []
    for i in range(200):
        user_id = f"user_{i % 60:03d}"
        days_ago = random.uniform(0, 90)
        event_ts = now - days_ago * 86400
        records.append({
            "entity_id": user_id,
            "event_ts": event_ts,
            "values": {
                "days_since_signup": random.randint(1, 900),
                "avg_session_minutes": round(random.gauss(18, 6), 2),
                "purchase_count_30d": random.randint(0, 12),
                "is_premium": random.random() < 0.25,
            },
        })

    # inject some invalid records to demonstrate validation rejecting bad writes
    for i in range(8):
        records.append({
            "entity_id": f"user_{random.randint(0, 59):03d}",
            "event_ts": now - random.uniform(0, 5) * 86400,
            "values": {
                "days_since_signup": -5,  # violates min=0
                "avg_session_minutes": round(random.gauss(18, 6), 2),
                "purchase_count_30d": random.randint(0, 12),
                "is_premium": random.random() < 0.25,
            },
        })

    resp = client.post(f"{GATEWAY}/api/feature-groups/{fg_id}/ingest-batch", json={"records": records})
    resp.raise_for_status()
    result = resp.json()
    print(f"  offline backfill: {result['accepted']} accepted, {result['rejected']} rejected (expected — invalid rows)")

    print("Writing live online records (deliberately skewed avg_session_minutes to demo drift detection)...")
    live_records = []
    for i in range(60):
        user_id = f"user_{i:03d}"
        live_records.append({
            "entity_id": user_id,
            "event_ts": now,
            "values": {
                "days_since_signup": random.randint(1, 900),
                # shifted mean vs. offline (18 -> 27) to simulate real-world skew,
                # e.g. a recent product change altering session behavior
                "avg_session_minutes": round(random.gauss(27, 6), 2),
                "purchase_count_30d": random.randint(0, 12),
                "is_premium": random.random() < 0.25,
            },
        })
    resp = client.post(f"{GATEWAY}/api/feature-groups/{fg_id}/ingest-batch", json={"records": live_records})
    resp.raise_for_status()
    result = resp.json()
    print(f"  online writes: {result['accepted']} accepted, {result['rejected']} rejected")

    print("\nDemo data seeded. Open the dashboard to explore:")
    print("  - Feature Groups tab: see 'user_features' with version 1")
    print("  - Quality tab: avg_session_minutes should show noticeable offline/online skew")
    print("  - Serving tab: try online lookup for 'user_005', or a training set as-of a past date")
    print(f"\n  http://localhost:8300/dashboard")


if __name__ == "__main__":
    main()
