"""Authentication helpers shared by all blueprints."""

from __future__ import annotations

from functools import wraps

from flask import abort, g, jsonify, redirect, request, session, url_for

from . import get_db


def current_user():
    if not hasattr(g, "current_user"):
        g.current_user = None
        uid = session.get("user_id")
        if uid is not None:
            g.current_user = get_db().execute(
                "SELECT * FROM users WHERE id = ?", (uid,)
            ).fetchone()
            if g.current_user and g.current_user["is_blocked"]:
                session.clear()
                g.current_user = None
        if g.current_user is None and session.get("user_id") is not None:
            session.clear()
    return g.current_user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            if request.path.startswith("/api/") or request.is_json:
                return jsonify({"error": "Требуется авторизация"}), 401
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if current_user()["role"] != "admin":
            abort(403, description="Только для администратора")
        return view(*args, **kwargs)

    return wrapped


def visible_device(device_id: int):
    """Return device if current user may access it, otherwise None."""
    user = current_user()
    if user is None:
        return None
    row = get_db().execute(
        "SELECT * FROM devices WHERE id = ?", (device_id,)
    ).fetchone()
    if row is None:
        return None
    if user["role"] == "admin" or row["owner_id"] == user["id"]:
        return row
    return None
