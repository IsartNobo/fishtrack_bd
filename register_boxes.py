"""
register_boxes.py
-----------------
One-time (or periodic) registration of physical smart boxes
into the fishtrack database.
"""

import os
import sqlite3
from datetime import datetime

# ---------- CONFIG ----------
BASE_DIR = r"C:\Users\israt\Desktop\fishtrack_realtime"
DB_PATH = os.path.join(BASE_DIR, "fishtrack.db")

# Example: create 10 permanent boxes BOX-001 .. BOX-010
TOTAL_BOXES = 10
BOX_PREFIX = "BOX"

# ---------- HELPERS ----------
def now_iso():
    return datetime.utcnow().isoformat() + "Z"

def db_connect():
    return sqlite3.connect(DB_PATH)

# ---------- MAIN ----------
def register_boxes():
    if not os.path.exists(DB_PATH):
        print("Database not found at", DB_PATH)
        return

    conn = db_connect()
    cur = conn.cursor()

    for i in range(1, TOTAL_BOXES + 1):
        box_id = f"{BOX_PREFIX}-{i:03d}"
        created_at = now_iso()
        cur.execute(
            "INSERT OR IGNORE INTO boxes (box_id, current_status, created_at) VALUES (?, ?, ?)",
            (box_id, "available", created_at)
        )
        print("Registered box:", box_id)

    conn.commit()
    conn.close()
    print(f"\n{TOTAL_BOXES} boxes registered successfully in database.")

if __name__ == "__main__":
    register_boxes()
