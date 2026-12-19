"""Create the demo administrator account used in install.sh."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from werkzeug.security import generate_password_hash

from app import _connect, init_db

init_db()
con = _connect()
try:
    exists = con.execute(
        "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", ("admin",)
    ).fetchone()
    if not exists:
        con.execute(
            "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
            ("admin", generate_password_hash("admin123")),
        )
        con.commit()
        print("Created admin / admin123")
    else:
        print("Admin already exists")
finally:
    con.close()
