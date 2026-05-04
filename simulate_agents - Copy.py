"""
simulate_agents.py
------------------
Simulates a real shipment using available boxes from DB.
Creates a batch, seals boxes, logs environment + tamper events,
and marks boxes delivered and reusable.
"""

import os
import sqlite3
import json
import hashlib
import hmac
import random
import uuid
import time
from datetime import datetime, timedelta

# ---------- CONFIG ----------
BASE_DIR = r"C:\Users\israt\Desktop\fishtrack"
DB_PATH = os.path.join(BASE_DIR, "fishtrack.db")

HATCHERY_CODE = "HC01"
SPECIES = "Tilapia"
BATCH_WEIGHT_KG = 500.0
BOX_COUNT = 5
SIM_LOG_INTERVAL_SEC = 5
SIM_DURATION_SEC = 60
TAMPER_CHANCE_PER_BOX = 0.2
HMAC_SECRET = "demo_shared_secret_please_replace"
BASE_LAT = 22.356900
BASE_LON = 91.783200

# ---------- HELPERS ----------
def now_iso():
    return datetime.utcnow().isoformat() + "Z"

def generate_batch_id(code):
    date_str = datetime.utcnow().strftime("%Y%m%d")
    short = uuid.uuid4().hex[:6].upper()
    return f"BATCH-{date_str}-{code}-{short}"

def generate_event_id():
    return "EVT-" + uuid.uuid4().hex

def canonical_hash(record):
    canonical = json.dumps(record, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()

def hmac_sign(hash_hex):
    return hmac.new(HMAC_SECRET.encode(), hash_hex.encode(), hashlib.sha256).hexdigest()

def db_connect():
    return sqlite3.connect(DB_PATH)

# ---------- DB ACTIONS ----------
def insert_batch(conn, batch):
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO batches (batch_id, hatchery_name, harvest_time, species, initial_weight_kg, box_count, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (batch["batch_id"], batch["hatchery_name"], batch["harvest_time"], batch["species"],
         batch["initial_weight_kg"], batch["box_count"], batch["status"], batch["created_at"])
    )
    conn.commit()

def insert_event(conn, event):
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO events (event_id, box_id, timestamp, event_type, temperature_c,
                            humidity_pct, latitude, longitude, trigger_source,
                            data_hash, signature_hmac, blockchain_tx, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        event["event_id"], event["box_id"], event["timestamp"], event["event_type"],
        event.get("temperature_c"), event.get("humidity_pct"),
        event.get("latitude"), event.get("longitude"), event["trigger_source"],
        event["data_hash"], event["signature_hmac"], None, event["created_at"]
    ))
    conn.commit()

def log_blockchain(conn, box_id, event_id):
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO blockchain_log (box_id, event_id, batch_hash, blockchain_tx,
                                    blockchain_address, timestamp, status)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (box_id, event_id, None, None, None, now_iso(), "pending"))
    conn.commit()

# ---------- HIGH-LEVEL OPERATIONS ----------
def get_available_boxes(conn, count):
    cur = conn.cursor()
    cur.execute("SELECT box_id FROM boxes WHERE current_status = 'available' LIMIT ?", (count,))
    rows = cur.fetchall()
    return [r[0] for r in rows]

def assign_and_seal_boxes(conn, batch, available_box_ids):
    boxes = []
    for box_id in available_box_ids:
        sensor_id = "SENSOR-" + uuid.uuid4().hex[:6].upper()
        sealed_time = now_iso()
        lat = round(BASE_LAT + random.uniform(-0.001, 0.001), 6)
        lon = round(BASE_LON + random.uniform(-0.001, 0.001), 6)
        temp = round(random.uniform(2.5, 6.0), 2)
        hum = round(random.uniform(70, 85), 2)

        cur = conn.cursor()
        cur.execute("""
            UPDATE boxes
               SET batch_id=?, sensor_id=?, sealed_time=?, sealed_location_lat=?, sealed_location_long=?,
                   initial_temp_c=?, initial_humidity_pct=?, current_status=?, created_at=?
             WHERE box_id=?;
        """, (batch["batch_id"], sensor_id, sealed_time, lat, lon, temp, hum,
              "sealed", sealed_time, box_id))
        conn.commit()

        # seal event
        event = {
            "event_id": generate_event_id(),
            "box_id": box_id,
            "timestamp": sealed_time,
            "event_type": "lid_closed",
            "temperature_c": temp,
            "humidity_pct": hum,
            "latitude": lat,
            "longitude": lon,
            "trigger_source": sensor_id,
            "created_at": sealed_time
        }
        add_event(conn, event)
        boxes.append({"box_id": box_id, "sensor_id": sensor_id})
    print("Assigned boxes:", available_box_ids)
    return boxes

def add_event(conn, event):
    record = {
        "event_id": event["event_id"],
        "box_id": event["box_id"],
        "timestamp": event["timestamp"],
        "event_type": event["event_type"],
        "temperature_c": event.get("temperature_c"),
        "humidity_pct": event.get("humidity_pct"),
        "latitude": event.get("latitude"),
        "longitude": event.get("longitude"),
        "trigger_source": event["trigger_source"]
    }
    data_hash = canonical_hash(record)
    event["data_hash"] = data_hash
    event["signature_hmac"] = hmac_sign(data_hash)
    insert_event(conn, event)
    log_blockchain(conn, event["box_id"], event["event_id"])

def simulate_journey(conn, batch, boxes):
    print("Simulating journey...")
    start = datetime.utcnow()
    end = start + timedelta(seconds=SIM_DURATION_SEC)

    while datetime.utcnow() < end:
        for b in boxes:
            t = now_iso()
            temp = round(random.uniform(2.0, 7.0), 2)
            hum = round(random.uniform(68.0, 88.0), 2)
            lat = round(BASE_LAT + random.uniform(-0.01, 0.01), 6)
            lon = round(BASE_LON + random.uniform(-0.01, 0.01), 6)
            e = {
                "event_id": generate_event_id(),
                "box_id": b["box_id"],
                "timestamp": t,
                "event_type": "environment_log",
                "temperature_c": temp,
                "humidity_pct": hum,
                "latitude": lat,
                "longitude": lon,
                "trigger_source": b["sensor_id"],
                "created_at": t
            }
            add_event(conn, e)

            if random.random() < TAMPER_CHANCE_PER_BOX:
                for etype in ["lid_open", "lid_close"]:
                    t2 = now_iso()
                    e2 = {
                        "event_id": generate_event_id(),
                        "box_id": b["box_id"],
                        "timestamp": t2,
                        "event_type": etype,
                        "trigger_source": b["sensor_id"],
                        "created_at": t2
                    }
                    add_event(conn, e2)
        time.sleep(SIM_LOG_INTERVAL_SEC)

    # mark delivered
    delivered_time = now_iso()
    for b in boxes:
        e = {
            "event_id": generate_event_id(),
            "box_id": b["box_id"],
            "timestamp": delivered_time,
            "event_type": "delivered",
            "trigger_source": "delivery_agent",
            "latitude": BASE_LAT,
            "longitude": BASE_LON,
            "created_at": delivered_time
        }
        add_event(conn, e)
        cur = conn.cursor()
        cur.execute("UPDATE boxes SET current_status='delivered' WHERE box_id=?", (b["box_id"],))
        conn.commit()

    cur = conn.cursor()
    cur.execute("UPDATE batches SET status='delivered' WHERE batch_id=?", (batch["batch_id"],))
    conn.commit()
    print("Journey finished and boxes marked delivered.")

def reuse_boxes(conn, boxes):
    """
    Instead of clearing batch_id, keep it for historical linking.
    Just mark boxes as available again for next use.
    """
    cur = conn.cursor()
    for b in boxes:
        cur.execute("UPDATE boxes SET current_status='available' WHERE box_id=?", (b["box_id"],))
    conn.commit()
    print("Boxes reset to available (batch_id retained for record linking).")


# ---------- MAIN ----------
def main():
    if not os.path.exists(DB_PATH):
        print("Database not found at", DB_PATH)
        return

    conn = db_connect()

    # create new batch
    batch = {
        "batch_id": generate_batch_id(HATCHERY_CODE),
        "hatchery_name": HATCHERY_CODE,
        "harvest_time": now_iso(),
        "species": SPECIES,
        "initial_weight_kg": BATCH_WEIGHT_KG,
        "box_count": BOX_COUNT,
        "status": "in_transit",
        "created_at": now_iso()
    }
    insert_batch(conn, batch)
    print("Created batch:", batch["batch_id"])

    available = get_available_boxes(conn, BOX_COUNT)
    if not available:
        print("No available boxes found! Register boxes first.")
        conn.close()
        return

    boxes = assign_and_seal_boxes(conn, batch, available)
    simulate_journey(conn, batch, boxes)
    reuse_boxes(conn, boxes)
    conn.close()
    print("Simulation complete.")

if __name__ == "__main__":
    main()
