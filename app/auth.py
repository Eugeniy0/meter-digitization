"""Registration, login and logout."""

from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import get_db
from .security import current_user

bp = Blueprint("auth", __name__)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user():
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        email = request.form.get("email", "").strip()
        if len(username) < 3 or len(password) < 6:
            flash("Логин — от 3 символов, пароль — от 6.", "error")
            return render_template("register.html")
        if email:
            from .mailer import valid_email

            if not valid_email(email):
                flash("Укажите корректный e-mail или оставьте поле пустым.", "error")
                return render_template("register.html")
        db = get_db()
        exists = db.execute(
            "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
        if exists:
            flash("Такой логин уже занят.", "error")
            return render_template("register.html")
        db.execute(
            "INSERT INTO users(username, password_hash, email, role) VALUES (?, ?, ?, 'user')",
            (username, generate_password_hash(password), email),
        )
        db.commit()
        flash("Регистрация выполнена. Войдите в систему.", "success")
        return redirect(url_for("auth.login"))
    return render_template("register.html")


MAX_ATTEMPTS = 20
LOCK_MINUTES = 30


def _attempt_key(username: str) -> str:
    return f"{(username or '').lower()}|{request.remote_addr or ''}"


def _is_locked(db, key: str) -> bool:
    from datetime import datetime

    row = db.execute(
        "SELECT locked_until FROM login_attempts WHERE identifier = ?", (key,)
    ).fetchone()
    if row is None or not row["locked_until"]:
        return False
    if datetime.now() < datetime.fromisoformat(row["locked_until"]):
        return True
    db.execute("DELETE FROM login_attempts WHERE identifier = ?", (key,))
    db.commit()
    return False


def _register_failure(db, key: str) -> bool:
    """Count a failed attempt; return True when the login gets locked."""
    from datetime import datetime, timedelta

    row = db.execute(
        "SELECT attempts FROM login_attempts WHERE identifier = ?", (key,)
    ).fetchone()
    attempts = (row["attempts"] if row else 0) + 1
    locked_until = None
    if attempts >= MAX_ATTEMPTS:
        locked_until = (datetime.now() + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec="seconds")
    db.execute(
        """INSERT INTO login_attempts(identifier, attempts, locked_until)
           VALUES (?, ?, ?)
           ON CONFLICT(identifier) DO UPDATE SET
             attempts = excluded.attempts, locked_until = excluded.locked_until""",
        (key, attempts, locked_until),
    )
    db.commit()
    return locked_until is not None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        key = _attempt_key(username)
        if _is_locked(db, key):
            flash(f"Слишком много неудачных попыток. Повторите через {LOCK_MINUTES} минут.", "error")
            return render_template("login.html")
        user = db.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            locked = _register_failure(db, key)
            message = "Неверный логин или пароль."
            if locked:
                message += f" Вход заблокирован на {LOCK_MINUTES} минут."
            flash(message, "error")
        elif user["is_blocked"]:
            flash("Аккаунт заблокирован администратором.", "error")
        else:
            from flask import session

            db.execute("DELETE FROM login_attempts WHERE identifier = ?", (key,))
            db.commit()
            session.clear()
            session["user_id"] = user["id"]
            flash(f"Здравствуйте, {user['username']}!", "success")
            from urllib.parse import urlsplit

            target = request.args.get("next") or url_for("dashboard.index")
            parts = urlsplit(target)
            # Only local paths: reject //evil.example, /\evil.example and URLs.
            if (
                not target.startswith("/")
                or target.startswith("//")
                or "\\" in target
                or any(ord(ch) < 32 for ch in target)
                or parts.scheme
                or parts.netloc
            ):
                target = url_for("dashboard.index")
            return redirect(target)
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    from flask import session

    session.clear()
    flash("Вы вышли из системы.", "success")
    return redirect(url_for("auth.login"))
