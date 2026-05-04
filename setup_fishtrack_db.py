"""
===================================================================
FishTrack Database Setup Script
===================================================================
Creates a local SQLite database for post-harvest IoT + Blockchain
fish traceability system.

Schema includes:
 - batches: overall fish batch info
 - boxes: each physical transport box
 - events: sensor readings (temperature, humidity, lid open/close)
 - blockchain_log: records of blockchain transactions

Author: Israt Zaman (Project: FishTrack)
===================================================================
"""

import os
import sqlite3
from datetime import datetime

# ------------------------------------------------------------------
# 1. Paths and constants
# ------------------------------------------------------------------
BASE_DIR = r"C:\Users\israt\Desktop\fishtrack_realtime"
DB_PATH = os.path.join(BASE_DIR, "fishtrack.db")

# Ensure directory exists
os.makedirs(BASE_DIR, exist_ok=True)

# ------------------------------------------------------------------
# 2. Connect to SQLite database (creates file if it doesn’t exist)
# ------------------------------------------------------------------
conn = sqlite3.connect(DB_PATH)
cursor = conn.cursor()

# ------------------------------------------------------------------
# 3. Create tables (only if they don’t already exist)
# ------------------------------------------------------------------
cursor.executescript(
    """
    CREATE TABLE IF NOT EXISTS batches (
        batch_id TEXT PRIMARY KEY,
        hatchery_name TEXT,
        harvest_time TEXT,
        species TEXT,
        initial_weight_kg REAL,
        box_count INTEGER,
        status TEXT,
        created_at TEXT
    );

    CREATE TABLE IF NOT EXISTS boxes (
        box_id TEXT PRIMARY KEY,
        batch_id TEXT,
        sensor_id TEXT,
        sealed_time TEXT,
        sealed_location_lat REAL,
        sealed_location_long REAL,
        initial_temp_c REAL,
        initial_humidity_pct REAL,
        current_status TEXT,
        hash_anchor TEXT,
        created_at TEXT,
        FOREIGN KEY (batch_id) REFERENCES batches (batch_id)
    );

    CREATE TABLE IF NOT EXISTS events (
        event_id TEXT PRIMARY KEY,
        box_id TEXT,
        timestamp TEXT,
        event_type TEXT,
        temperature_c REAL,
        humidity_pct REAL,
        latitude REAL,
        longitude REAL,
        trigger_source TEXT,
        data_hash TEXT,
        signature_hmac TEXT,
        blockchain_tx TEXT,
        created_at TEXT,
        FOREIGN KEY (box_id) REFERENCES boxes (box_id)
    );

    CREATE TABLE IF NOT EXISTS blockchain_log (
        log_id INTEGER PRIMARY KEY AUTOINCREMENT,
        box_id TEXT,
        event_id TEXT,
        batch_hash TEXT,
        blockchain_tx TEXT,
        blockchain_address TEXT,
        timestamp TEXT,
        status TEXT,
        FOREIGN KEY (event_id) REFERENCES events (event_id)
    );
    """
)

# ------------------------------------------------------------------
# 4. Confirm setup and display results
# ------------------------------------------------------------------
conn.commit()

# Check tables
cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
tables = cursor.fetchall()

print("FishTrack database setup complete.")
print("Database file created at:", DB_PATH)
print()
print("Tables available:")
for t in tables:
    print("-", t[0])

print()
print("Run this script again safely — it will not overwrite existing data.")
print("Completed at:", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

conn.close()
