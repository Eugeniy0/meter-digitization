"""Populate demo data for the video demonstration (3 devices, history, anomaly)."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from werkzeug.security import generate_password_hash

from app import _connect, init_db

explicit_password = os.environ.get("DEMO_PASSWORD")
password = explicit_password or "demo123"

init_db()
con = _connect()
try:
    user = con.execute(
        "SELECT id FROM users WHERE username = ? COLLATE NOCASE", ("demo",)
    ).fetchone()
    if user is None:
        cur = con.execute(
            "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'user')",
            ("demo", generate_password_hash(password)),
        )
        user_id = cur.lastrowid
    else:
        user_id = user["id"]
        if explicit_password:
            con.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(explicit_password), user_id),
            )
            con.commit()

    existing = con.execute("SELECT COUNT(*) AS n FROM devices").fetchone()["n"]
    if existing == 0:
        devices = [
            ("water", "W-2026-001", "Кухня, кв. 12", 6, 1),
            ("electricity", "E-2026-002", "Щитовая, этаж 2", 6, 1),
            ("water", "W-2026-003", "Ванная, кв. 12", 5, 1),
        ]
        ids = []
        for kind, serial, location, digits, dials in devices:
            cur = con.execute(
                """INSERT INTO devices(owner_id, kind, serial, location, digits, dials)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (user_id, kind, serial, location, digits, dials),
            )
            ids.append(cur.lastrowid)

        readings = [
            (ids[0], "2025-12-01T10:00", 1000),
            (ids[0], "2026-01-01T10:00", 1012),
            (ids[0], "2026-02-01T10:00", 1025),
            (ids[1], "2025-12-01T10:00", 45200),
            (ids[1], "2026-01-01T10:00", 45580),
            (ids[2], "2026-01-01T10:00", 300),
        ]
        for device_id, at, value in readings:
            con.execute(
                """INSERT INTO readings(device_id, user_id, reading_at, value)
                   VALUES (?, ?, ?, ?)""",
                (device_id, user_id, at, value),
            )
        con.commit()
        print("Demo data created: demo / " + password)
    else:
        print("Demo data already present")
finally:
    con.close()
