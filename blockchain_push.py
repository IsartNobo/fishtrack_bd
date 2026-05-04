"""
blockchain_push.py
------------------
Computes batch-level hashes from the local fishtrack database and
anchors them to the deployed FishBatchRegistry smart contract.
"""

import os
import sqlite3
import hashlib
import json
from web3 import Web3

# ---------------- CONFIG ----------------
BASE_DIR = r"C:\Users\israt\Desktop\fishtrack_realtime"
DB_PATH = os.path.join(BASE_DIR, "fishtrack.db")

# Local Ganache blockchain
GANACHE_URL = "http://127.0.0.1:8545"

# Replace this with your actual deployed contract address
CONTRACT_ADDRESS = "0xAD9593461a488CB2ac49715266a090d081392e9c"

# Load ABI file (Truffle output)
ABI_PATH = os.path.join(BASE_DIR, "build", "contracts", "FishBatchRegistry.json")

# ---------------- HELPER FUNCTIONS ----------------
def db_connect():
    return sqlite3.connect(DB_PATH)

def get_batch_events(conn, batch_id):
    cur = conn.cursor()
    cur.execute("""
        SELECT data_hash FROM events
        WHERE box_id IN (SELECT box_id FROM boxes WHERE batch_id = ?)
        ORDER BY timestamp
    """, (batch_id,))
    return [r[0] for r in cur.fetchall()]

def compute_batch_hash(hash_list):
    combined = "".join(hash_list)
    return hashlib.sha256(combined.encode()).hexdigest()

# ---------------- MAIN ----------------
def push_to_blockchain(batch_id):
    if not os.path.exists(DB_PATH):
        print("Database not found at", DB_PATH)
        return

    conn = db_connect()
    events = get_batch_events(conn, batch_id)

    if not events:
        print("No events found for batch:", batch_id)
        conn.close()
        return

    batch_hash = compute_batch_hash(events)
    print("Computed batch hash:", batch_hash)

    # Setup blockchain connection
    w3 = Web3(Web3.HTTPProvider(GANACHE_URL))
    if not w3.is_connected():
        print("Error: Could not connect to Ganache at", GANACHE_URL)
        return

    with open(ABI_PATH, "r") as f:
        contract_json = json.load(f)
        abi = contract_json["abi"]

    contract = w3.eth.contract(address=CONTRACT_ADDRESS, abi=abi)

    account = w3.eth.accounts[0]
    print("Using account:", account)

    # Send transaction
    tx_hash = contract.functions.storeBatchHash(batch_id, batch_hash).transact({
        "from": account
    })
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    print("Transaction confirmed. Hash:", tx_hash.hex())

    # Update database log
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO blockchain_log (box_id, event_id, batch_hash, blockchain_tx, blockchain_address, timestamp, status)
        VALUES (?, ?, ?, ?, ?, datetime('now'), ?)
    """, (None, None, batch_hash, tx_hash.hex(), CONTRACT_ADDRESS, "confirmed"))
    conn.commit()
    conn.close()

    print("Blockchain log updated in local database.")

# ---------------- ENTRY ----------------
if __name__ == "__main__":
    batch_id = input("Enter batch ID to push: ").strip()
    push_to_blockchain(batch_id)
