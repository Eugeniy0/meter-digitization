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
        if len(username) < 3 or len(password) < 6:
            flash("Логин — от 3 символов, пароль — от 6.", "error")
            return render_template("register.html")
        db = get_db()
        exists = db.execute(
            "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
        if exists:
            flash("Такой логин уже занят.", "error")
            return render_template("register.html")
        db.execute(
            "INSERT INTO users(username, password_hash, role) VALUES (?, ?, 'user')",
            (username, generate_password_hash(password)),
        )
        db.commit()
        flash("Регистрация выполнена. Войдите в систему.", "success")
        return redirect(url_for("auth.login"))
    return render_template("register.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Неверный логин или пароль.", "error")
        elif user["is_blocked"]:
            flash("Аккаунт заблокирован администратором.", "error")
        else:
            from flask import session

            session.clear()
            session["user_id"] = user["id"]
            flash(f"Здравствуйте, {user['username']}!", "success")
            from urllib.parse import urlsplit

            target = request.args.get("next") or url_for("dashboard.index")
            parts = urlsplit(target)
            # Only local paths: reject //evil.example and absolute URLs.
            if parts.scheme or parts.netloc or not parts.path.startswith("/"):
                target = url_for("dashboard.index")
            return redirect(target)
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    from flask import session

    session.clear()
    flash("Вы вышли из системы.", "success")
    return redirect(url_for("auth.login"))
