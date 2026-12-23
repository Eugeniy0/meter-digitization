"""Create the administrator account.

The password comes from ADMIN_PASSWORD (install.sh generates a random one);
the development default is admin123.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from werkzeug.security import generate_password_hash

from app import _connect, init_db

password = os.environ.get("ADMIN_PASSWORD") or "admin123"

init_db()
con = _connect()
try:
    exists = con.execute(
        "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", ("admin",)
    ).fetchone()
    if not exists:
        con.execute(
            "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'admin')",
            ("admin", generate_password_hash(password)),
        )
        con.commit()
        print("Created admin")
    else:
        print("Admin already exists")
finally:
    con.close()
