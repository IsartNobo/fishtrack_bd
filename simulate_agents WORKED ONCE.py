"""
simulate_agents.py
------------------
Simulates a fisheries IoT journey from harvest to delivery,
then automatically computes and pushes the batch hash to blockchain.
Real-time temperature and hall effect (lid open/close) come from Arduino over WiFi.
"""

import os
import sqlite3
import json
import hashlib
import hmac
import random
import uuid
import time
import socket
from datetime import datetime, timedelta
from web3 import Web3

# ---------- CONFIG ----------
BASE_DIR = r"C:\Users\israt\Desktop\fishtrack_realtime"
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

# Blockchain connection
GANACHE_URL = "http://127.0.0.1:8545"
CONTRACT_ADDRESS = "0x8290Ab08980ac5f47D43db614511c7a6F69B51dc"
ABI_PATH = os.path.join(BASE_DIR, "build", "contracts", "FishBatchRegistry.json")

# Arduino listener
LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 8080

# ---------- SHARED SENSOR STATE ----------
_latest_temp = {"value": None}
_hall_events = []  # queued "lid_open" / "lid_closed" strings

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

def log_blockchain(conn, box_id, event_id, batch_hash, tx_hash, address, status):
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO blockchain_log (box_id, event_id, batch_hash, blockchain_tx, blockchain_address, timestamp, status)
        VALUES (?, ?, ?, ?, ?, datetime('now'), ?)
    """, (box_id, event_id, batch_hash, tx_hash, address, status))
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

# ---------- ARDUINO HTTP LISTENER (procedural) ----------
def parse_request_path(raw):
    """Extract path string from a raw HTTP request."""
    try:
        first_line = raw.split("\r\n")[0]  # e.g. "GET /sensor?type=temp&value=24.5 HTTP/1.1"
        path = first_line.split(" ")[1]
        return path
    except Exception:
        return ""

def parse_query(path):
    """Return dict of query params from a path string."""
    params = {}
    if "?" not in path:
        return params
    query = path.split("?", 1)[1]
    for part in query.split("&"):
        if "=" in part:
            k, v = part.split("=", 1)
            params[k] = v
    return params

def handle_arduino_connection(conn_sock):
    """Read one HTTP request from Arduino and update shared sensor state."""
    try:
        raw = conn_sock.recv(1024).decode("utf-8", errors="ignore")
        path = parse_request_path(raw)
        params = parse_query(path)

        stype = params.get("type")
        if stype == "temp":
            _latest_temp["value"] = float(params["value"])
            print(f"[Arduino] temp = {_latest_temp['value']} °C")
        elif stype == "hall":
            event = params.get("event")
            if event:
                _hall_events.append(event)
                print(f"[Arduino] hall = {event}")

        response = "HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK"
        conn_sock.sendall(response.encode())
    except Exception as e:
        print("Socket error:", e)
    finally:
        conn_sock.close()

# ---------- LIVE JOURNEY ----------
def live_journey(conn, batch, boxes, duration_sec=SIM_DURATION_SEC):
    """
    Replaces simulate_journey.
    Listens for real Arduino temperature + hall effect events.
    Box IDs, sensor IDs, humidity, and GPS remain simulated.
    """
    server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_sock.bind((LISTEN_HOST, LISTEN_PORT))
    server_sock.listen(10)
    server_sock.settimeout(1.0)  # non-blocking poll so the loop can still run
    print(f"Listening for Arduino on port {LISTEN_PORT} for {duration_sec}s...")

    end = datetime.utcnow() + timedelta(seconds=duration_sec)

    while datetime.utcnow() < end:

        # Accept any incoming Arduino connections (non-blocking)
        try:
            client_sock, _ = server_sock.accept()
            handle_arduino_connection(client_sock)
        except socket.timeout:
            pass  # no data right now, continue loop

        # Log environment event for each box
        for b in boxes:
            ts = now_iso()

            # Temperature: real from Arduino, fallback to random if not yet received
            temp = _latest_temp["value"] if _latest_temp["value"] is not None \
                   else round(random.uniform(2.0, 7.0), 2)

            add_event(conn, {
                "event_id":       generate_event_id(),
                "box_id":         b["box_id"],
                "timestamp":      ts,
                "event_type":     "environment_log",
                "temperature_c":  temp,
                "humidity_pct":   round(random.uniform(68.0, 88.0), 2),  # simulated
                "latitude":       round(BASE_LAT + random.uniform(-0.01, 0.01), 6),
                "longitude":      round(BASE_LON + random.uniform(-0.01, 0.01), 6),
                "trigger_source": b["sensor_id"],
                "created_at":     ts
            })

            # Drain hall effect queue — real lid events from Arduino
            while _hall_events:
                etype = _hall_events.pop(0)
                t2 = now_iso()
                add_event(conn, {
                    "event_id":       generate_event_id(),
                    "box_id":         b["box_id"],
                    "timestamp":      t2,
                    "event_type":     etype,
                    "trigger_source": b["sensor_id"],
                    "created_at":     t2
                })

        time.sleep(SIM_LOG_INTERVAL_SEC)

    server_sock.close()

    # Mark all boxes delivered
    delivered_time = now_iso()
    for b in boxes:
        add_event(conn, {
            "event_id":       generate_event_id(),
            "box_id":         b["box_id"],
            "timestamp":      delivered_time,
            "event_type":     "delivered",
            "trigger_source": "delivery_agent",
            "latitude":       BASE_LAT,
            "longitude":      BASE_LON,
            "created_at":     delivered_time
        })
        conn.cursor().execute(
            "UPDATE boxes SET current_status='delivered' WHERE box_id=?", (b["box_id"],))
    conn.commit()
    print("Journey finished and boxes marked delivered.")

# ---------- BLOCKCHAIN PUSH ----------
def compute_batch_hash(conn, batch_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT data_hash FROM events
        WHERE box_id IN (SELECT box_id FROM boxes WHERE batch_id = ?)
        ORDER BY timestamp
    """, (batch_id,))
    rows = cur.fetchall()
    if not rows:
        return None
    combined = "".join([r[0] for r in rows])
    return hashlib.sha256(combined.encode()).hexdigest()

def push_to_blockchain(conn, batch_id):
    print("Anchoring batch to blockchain...")
    w3 = Web3(Web3.HTTPProvider(GANACHE_URL))
    if not w3.is_connected():
        print("Error: Could not connect to Ganache.")
        return
    if not os.path.exists(ABI_PATH):
        print("Error: ABI file not found.")
        return

    with open(ABI_PATH, "r") as f:
        contract_json = json.load(f)
        abi = contract_json["abi"]

    contract = w3.eth.contract(address=CONTRACT_ADDRESS, abi=abi)
    account = w3.eth.accounts[0]

    batch_hash = compute_batch_hash(conn, batch_id)
    if not batch_hash:
        print("No events found for this batch.")
        return

    tx_hash = contract.functions.storeBatchHash(batch_id, batch_hash).transact({"from": account})
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    log_blockchain(conn, None, None, batch_hash, tx_hash.hex(), CONTRACT_ADDRESS, "confirmed")
    print("Batch anchored successfully. TX:", tx_hash.hex())

# ---------- MAIN ----------
def reuse_boxes(conn, boxes):
    cur = conn.cursor()
    for b in boxes:
        cur.execute("UPDATE boxes SET current_status='available' WHERE box_id=?", (b["box_id"],))
    conn.commit()
    print("Boxes reset to available (batch_id retained).")

def main():
    if not os.path.exists(DB_PATH):
        print("Database not found at", DB_PATH)
        return

    conn = db_connect()
    batch = {
        "batch_id":         generate_batch_id(HATCHERY_CODE),
        "hatchery_name":    HATCHERY_CODE,
        "harvest_time":     now_iso(),
        "species":          SPECIES,
        "initial_weight_kg": BATCH_WEIGHT_KG,
        "box_count":        BOX_COUNT,
        "status":           "in_transit",
        "created_at":       now_iso()
    }
    insert_batch(conn, batch)
    print("Created batch:", batch["batch_id"])

    available = get_available_boxes(conn, BOX_COUNT)
    if not available:
        print("No available boxes found! Register boxes first.")
        conn.close()
        return

    boxes = assign_and_seal_boxes(conn, batch, available)
    live_journey(conn, batch, boxes)           # <-- replaces simulate_journey
    push_to_blockchain(conn, batch["batch_id"])
    reuse_boxes(conn, boxes)

    conn.close()
    print("Simulation + blockchain anchoring complete.")

if __name__ == "__main__":
    main()
