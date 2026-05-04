"""
verify_hashes_debug.py
----------------------
Verbose debug version of end-to-end verification for fisheries IoT data.

Adds step-by-step logging to identify where execution stops.
"""

import os
import sqlite3
import json
import hashlib
import hmac
from datetime import datetime
from web3 import Web3
import warnings

warnings.filterwarnings("ignore", category=UserWarning)

print("=== verify_hashes_debug: Script started ===")

# ---------------- CONFIG ----------------
BASE_DIR = r"C:\Users\israt\Desktop\fishtrack_realtime"
DB_PATH = os.path.join(BASE_DIR, "fishtrack.db")

GANACHE_URL = "http://127.0.0.1:8545"
CONTRACT_ADDRESS = "0xAD9593461a488CB2ac49715266a090d081392e9c"
ABI_PATH = os.path.join(BASE_DIR, "build", "contracts", "FishBatchRegistry.json")

HMAC_SECRET = "demo_shared_secret_please_replace"

# ---------------- HELPERS ----------------
def canonical_hash(record):
    canonical = json.dumps(record, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()

def hmac_sign(hash_hex):
    return hmac.new(HMAC_SECRET.encode(), hash_hex.encode(), hashlib.sha256).hexdigest()

def db_connect():
    print("[DB] Connecting to database:", DB_PATH)
    if not os.path.exists(DB_PATH):
        print("[DB] ERROR: Database not found!")
    conn = sqlite3.connect(DB_PATH)
    print("[DB] Connection successful.")
    return conn

def compute_batch_hash(conn, batch_id):
    print(f"[HASH] Computing batch hash for {batch_id} ...")
    cur = conn.cursor()
    cur.execute("""
        SELECT data_hash FROM events
        WHERE box_id IN (SELECT box_id FROM boxes WHERE batch_id = ?)
        ORDER BY timestamp
    """, (batch_id,))
    rows = cur.fetchall()
    print(f"[HASH] Found {len(rows)} events for this batch.")
    if not rows:
        return None
    combined = "".join([r[0] for r in rows])
    batch_hash = hashlib.sha256(combined.encode()).hexdigest()
    print(f"[HASH] Computed batch hash: {batch_hash[:16]}...")
    return batch_hash

# ---------------- VERIFICATION ----------------
def verify_local_events(conn):
    print("\n=== Step 1: Verifying local data integrity ===")
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM events")
    total = cur.fetchone()[0]
    print(f"[Local] Total events found: {total}")
    if total == 0:
        print("[Local] No events found. Skipping hash check.")
        return True

    cur.execute("""
        SELECT event_id, box_id, timestamp, event_type,
               temperature_c, humidity_pct, latitude, longitude,
               trigger_source, data_hash, signature_hmac
          FROM events
         ORDER BY event_id
    """)
    rows = cur.fetchall()
    mismatches = []

    print(f"[Local] Starting hash verification on {len(rows)} records...")

    for i, r in enumerate(rows, 1):
        (event_id, box_id, timestamp, event_type,
         temp, hum, lat, lon, trigger_source,
         stored_hash, stored_hmac) = r

        record = {
            "event_id": event_id,
            "box_id": box_id,
            "timestamp": timestamp,
            "event_type": event_type,
            "temperature_c": temp,
            "humidity_pct": hum,
            "latitude": lat,
            "longitude": lon,
            "trigger_source": trigger_source
        }

        recomputed_hash = canonical_hash(record)
        recomputed_hmac = hmac_sign(recomputed_hash)

        if recomputed_hash != stored_hash or recomputed_hmac != stored_hmac:
            mismatches.append(event_id)

        if i % 100 == 0:
            print(f"[Local] Verified {i}/{len(rows)} events...")

    if mismatches:
        print(f"[Local] Tampering detected in {len(mismatches)} events.")
        for eid in mismatches[:5]:
            print(" -", eid)
    else:
        print("[Local] All local events verified successfully.")
    return len(mismatches) == 0

def verify_blockchain_anchor(conn):
    print("\n=== Step 2: Verifying blockchain batch anchors ===")

    print("[Chain] Connecting to Ganache at", GANACHE_URL)
    w3 = Web3(Web3.HTTPProvider(GANACHE_URL))
    if not w3.is_connected():
        print("[Chain] ERROR: Cannot connect to Ganache blockchain.")
        return False
    print("[Chain] Connected to blockchain node.")

    if not os.path.exists(ABI_PATH):
        print("[Chain] ERROR: ABI file not found at", ABI_PATH)
        return False
    print("[Chain] ABI file found. Loading...")

    with open(ABI_PATH, "r") as f:
        contract_json = json.load(f)
        abi = contract_json["abi"]

    contract = w3.eth.contract(address=CONTRACT_ADDRESS, abi=abi)
    print("[Chain] Contract loaded successfully.")

    cur = conn.cursor()
    cur.execute("SELECT DISTINCT batch_id FROM batches WHERE status='delivered'")
    batch_ids = [r[0] for r in cur.fetchall()]
    print(f"[Chain] Found {len(batch_ids)} delivered batches to verify.")

    if not batch_ids:
        print("[Chain] No delivered batches found.")
        return True

    mismatched_batches = []

    for bid in batch_ids:
        print(f"[Chain] Checking batch {bid}...")
        local_batch_hash = compute_batch_hash(conn, bid)
        if not local_batch_hash:
            print(f"[Chain] No local events found for batch {bid}. Skipping.")
            continue

        try:
            onchain_hash = contract.functions.getBatchHash(bid).call()
            print(f"[Chain] On-chain hash: {onchain_hash[:16]}...")
        except Exception as e:
            print(f"[Chain] ERROR fetching on-chain hash for {bid}: {e}")
            onchain_hash = None

        if onchain_hash and onchain_hash == local_batch_hash:
            print(f"[Chain] Batch {bid} verified successfully.")
        else:
            print(f"[Chain] Batch {bid} MISMATCH or not recorded on-chain.")
            mismatched_batches.append(bid)

    if mismatched_batches:
        print("\n[Chain] Blockchain verification failed for batches:")
        for b in mismatched_batches:
            print(" -", b)
    else:
        print("\n[Chain] All batch anchors match blockchain records.")
    return len(mismatched_batches) == 0

# ---------------- MAIN ----------------
def main():
    print("=== verify_hashes_debug: main() started ===")
    if not os.path.exists(DB_PATH):
        print("ERROR: Database not found at", DB_PATH)
        return

    conn = db_connect()
    print("Database connected successfully.")

    local_ok = verify_local_events(conn)
    print("Local verification complete:", "OK" if local_ok else "FAILED")

    chain_ok = verify_blockchain_anchor(conn)
    print("Blockchain verification complete:", "OK" if chain_ok else "FAILED")

    conn.close()
    print("Database connection closed.")

    print("\n=== SUMMARY ===")
    print(" Local DB integrity:", "OK" if local_ok else "FAILED")
    print(" Blockchain anchor check:", "OK" if chain_ok else "FAILED")
    print("\nCompleted at", datetime.utcnow().isoformat() + "Z")

if __name__ == "__main__":
    main()
