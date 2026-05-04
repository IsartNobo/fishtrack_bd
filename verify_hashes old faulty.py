"""
verify_hashes.py
----------------
End-to-end verification of fisheries IoT traceability data.

Checks:
  1. Local data integrity by recomputing event hashes and HMACs.
  2. Batch-level blockchain verification: compares local recomputed batch_hash
     against the one stored in the FishBatchRegistry smart contract.
"""

import os
import sqlite3
import json
import hashlib
import hmac
from datetime import datetime
from web3 import Web3

# ---------------- CONFIG ----------------
BASE_DIR = r"C:\Users\israt\Desktop\fishtrack"
DB_PATH = os.path.join(BASE_DIR, "fishtrack.db")

# Blockchain connection details
GANACHE_URL = "http://127.0.0.1:8545"
CONTRACT_ADDRESS = "0xF473083F369ec24488166Ba358F4d377e8cB6655"
ABI_PATH = os.path.join(BASE_DIR, "build", "contracts", "FishBatchRegistry.json")

# Shared secret used by IoT devices
HMAC_SECRET = "demo_shared_secret_please_replace"

# ---------------- HELPERS ----------------
def canonical_hash(record):
    canonical = json.dumps(record, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()

def hmac_sign(hash_hex):
    return hmac.new(HMAC_SECRET.encode(), hash_hex.encode(), hashlib.sha256).hexdigest()

def db_connect():
    return sqlite3.connect(DB_PATH)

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

# ---------------- VERIFICATION ----------------
def verify_local_events(conn):
    print("Verifying local data integrity...")
    cur = conn.cursor()
    cur.execute("""
        SELECT event_id, box_id, timestamp, event_type,
               temperature_c, humidity_pct, latitude, longitude,
               trigger_source, data_hash, signature_hmac
          FROM events
         ORDER BY event_id
    """)
    rows = cur.fetchall()
    mismatches = []

    for r in rows:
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

    if mismatches:
        print("Local tampering detected in events:", len(mismatches))
        for eid in mismatches[:10]:
            print(" -", eid)
    else:
        print("All local events verified successfully.")
    return len(mismatches) == 0

def verify_blockchain_anchor(conn):
    print("\nVerifying blockchain batch anchors...")

    w3 = Web3(Web3.HTTPProvider(GANACHE_URL))
    if not w3.is_connected():
        print("Error: cannot connect to Ganache blockchain.")
        return False

    with open(ABI_PATH, "r") as f:
        contract_json = json.load(f)
        abi = contract_json["abi"]

    contract = w3.eth.contract(address=CONTRACT_ADDRESS, abi=abi)

    cur = conn.cursor()
    cur.execute("SELECT DISTINCT batch_id FROM batches WHERE status='delivered'")
    batch_ids = [r[0] for r in cur.fetchall()]

    if not batch_ids:
        print("No delivered batches found.")
        return True

    mismatched_batches = []

    for bid in batch_ids:
        local_batch_hash = compute_batch_hash(conn, bid)
        if not local_batch_hash:
            continue

        try:
            onchain_hash = contract.functions.getBatchHash(bid).call()
        except Exception as e:
            print("Error fetching on-chain hash for", bid, ":", e)
            onchain_hash = None

        if onchain_hash and onchain_hash == local_batch_hash:
            print("Batch", bid, "verified successfully.")
        else:
            print("Batch", bid, "MISMATCH or not recorded on-chain.")
            mismatched_batches.append(bid)

    if mismatched_batches:
        print("\nBlockchain verification failed for batches:")
        for b in mismatched_batches:
            print(" -", b)
    else:
        print("\nAll batch anchors match blockchain records.")

    return len(mismatched_batches) == 0

# --------------
