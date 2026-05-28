"""SQLite day-boundary persistence for Emergent.
Saves full WorldState JSON to a local SQLite database every sim-day.
Supports resume-on-restart for the 'walk away and return' use case."""
import sqlite3
import json
import time
import hashlib

DB_PATH = "emergent_snapshots.db"


def save_snapshot(world_state: dict, day: float, tick: int):
    """Save a world state snapshot to SQLite. Keeps last 5 snapshots."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            day REAL, tick INTEGER, saved_at TEXT,
            world_json TEXT, checksum TEXT
        )
    """)
    js = json.dumps(world_state)
    checksum = hashlib.md5(js.encode()).hexdigest()
    conn.execute("INSERT INTO snapshots (day, tick, saved_at, world_json, checksum) VALUES (?,?,?,?,?)",
                 (day, tick, time.strftime('%Y-%m-%dT%H:%M:%S'), js, checksum))
    conn.commit()
    # Keep only last 5 snapshots
    conn.execute("DELETE FROM snapshots WHERE id NOT IN (SELECT id FROM snapshots ORDER BY id DESC LIMIT 5)")
    conn.commit()
    conn.close()


def load_latest_snapshot():
    """Load the most recent snapshot from SQLite.
    Returns (day, world_dict) or (None, None) if no snapshot exists."""
    try:
        conn = sqlite3.connect(DB_PATH)
        row = conn.execute("SELECT day, world_json FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
        conn.close()
        if row:
            return row[0], json.loads(row[1])
    except (sqlite3.Error, json.JSONDecodeError, FileNotFoundError):
        pass
    return None, None