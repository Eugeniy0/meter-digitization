"""Create the administrator account.

Default password: admin123. Override with ADMIN_PASSWORD=... (for example
ADMIN_PASSWORD=900901 sudo -E bash install.sh).
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from werkzeug.security import generate_password_hash

from app import _connect, init_db

explicit_password = os.environ.get("ADMIN_PASSWORD")
password = explicit_password or "admin123"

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
    elif explicit_password:
        # An explicitly requested password is applied on reinstall too.
        con.execute(
            "UPDATE users SET password_hash = ? WHERE username = 'admin'",
            (generate_password_hash(explicit_password),),
        )
        con.commit()
        print("Admin password updated")
    else:
        print("Admin already exists")
finally:
    con.close()
