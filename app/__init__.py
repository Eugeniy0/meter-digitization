"""Web application for digitizing analog meter readings."""

from __future__ import annotations

import os
import secrets
import sqlite3
from pathlib import Path

from flask import Flask, abort, g, request, session

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "meter.db"
UPLOAD_DIR = BASE_DIR / "data" / "uploads"


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = _connect()
    return g.db


def close_db(error=None) -> None:
    con = g.pop("db", None)
    if con is not None:
        con.close()


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    schema = (BASE_DIR / "schema.sql").read_text(encoding="utf-8")
    con = _connect()
    try:
        con.executescript(schema)
        # Lightweight migration for databases created before the email column.
        user_columns = {row[1] for row in con.execute("PRAGMA table_info(users)")}
        if "email" not in user_columns:
            con.execute("ALTER TABLE users ADD COLUMN email TEXT NOT NULL DEFAULT ''")
        con.commit()
    finally:
        con.close()


def _current_user_for_templates():
    from .security import current_user

    return current_user()


def _static_version() -> int:
    """Cache-busting version for static files (changes when they change)."""
    latest = 0
    for name in ("style.css", "app.js"):
        try:
            latest = max(latest, int((BASE_DIR / "static" / name).stat().st_mtime))
        except OSError:
            continue
    return latest


def csrf_token() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return token


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, template_folder="../templates", static_folder="../static")
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "olympiad-dev-secret-key"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=25 * 1024 * 1024,
        DATABASE=DB_PATH,
        UPLOAD_DIR=UPLOAD_DIR,
    )
    if test_config:
        app.config.update(test_config)

    init_db()
    app.teardown_appcontext(close_db)
    app.context_processor(
        lambda: {
            "current_user": _current_user_for_templates(),
            "_csrf_token": csrf_token(),
            "static_version": _static_version(),
        }
    )

    @app.before_request
    def _csrf_protect():
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return
        if app.config.get("TESTING") and not app.config.get("CSRF_PROTECT_TESTS"):
            return
        expected = session.get("_csrf_token")
        sent = request.form.get("_csrf_token") or request.headers.get("X-CSRF-Token")
        if not expected or not sent or not secrets.compare_digest(str(sent), str(expected)):
            abort(400, description="Недействительный CSRF-токен")

    from . import admin, api, auth, dashboard, devices, exports, training

    for module in (auth, dashboard, devices, api, exports, admin, training):
        app.register_blueprint(module.bp)

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'",
        )
        if request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000"
            )
        return response

    @app.errorhandler(413)
    def too_large(_error):
        from flask import redirect, flash, url_for

        flash("Файл слишком большой (максимум 25 МБ).", "error")
        return redirect(url_for("dashboard.index"))

    return app


app = create_app()
