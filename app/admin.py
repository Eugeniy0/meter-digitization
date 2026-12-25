"""Administrator panel: users, thresholds and summary reports."""

from __future__ import annotations

import csv
import io
import math

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from . import get_db
from .security import admin_required, current_user

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/users")
@admin_required
def users():
    rows = get_db().execute(
        """SELECT u.*, (SELECT COUNT(*) FROM devices d WHERE d.owner_id = u.id) AS device_count
           FROM users u ORDER BY u.id"""
    ).fetchall()
    return render_template("admin_users.html", users=rows)


@bp.route("/users/<int:user_id>/role", methods=["POST"])
@admin_required
def change_role(user_id: int):
    role = request.form.get("role")
    if role not in ("user", "admin"):
        flash("Некорректная роль.", "error")
        return redirect(url_for("admin.users"))
    if user_id == current_user()["id"] and role != "admin":
        flash("Нельзя снять права администратора с себя.", "error")
        return redirect(url_for("admin.users"))
    db = get_db()
    db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
    db.commit()
    flash("Роль обновлена.", "success")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/block", methods=["POST"])
@admin_required
def toggle_block(user_id: int):
    if user_id == current_user()["id"]:
        flash("Нельзя заблокировать себя.", "error")
        return redirect(url_for("admin.users"))
    db = get_db()
    db.execute(
        "UPDATE users SET is_blocked = CASE is_blocked WHEN 1 THEN 0 ELSE 1 END WHERE id = ?",
        (user_id,),
    )
    db.commit()
    flash("Статус блокировки изменён.", "success")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/delete", methods=["POST"])
@admin_required
def delete_user(user_id: int):
    if user_id == current_user()["id"]:
        flash("Нельзя удалить себя.", "error")
        return redirect(url_for("admin.users"))
    db = get_db()
    row = db.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        abort(404)
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.commit()
    flash(f"Пользователь {row['username']} удалён вместе с его приборами.", "success")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/reset-password", methods=["POST"])
@admin_required
def reset_password(user_id: int):
    password = request.form.get("password", "")
    if len(password) < 6:
        flash("Новый пароль должен содержать не менее 6 символов.", "error")
        return redirect(url_for("admin.users"))
    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (generate_password_hash(password), user_id),
    )
    db.commit()
    flash("Пароль сброшен.", "success")
    return redirect(url_for("admin.users"))


@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    db = get_db()
    if request.method == "POST":
        values = {
            "growth_percent": request.form.get("growth_percent", "30"),
            "min_interval_hours": request.form.get("min_interval_hours", "1"),
            "max_interval_days": request.form.get("max_interval_days", "120"),
        }
        try:
            for key, value in values.items():
                if key in ("growth_percent", "min_interval_hours", "max_interval_days"):
                    number = float(value.replace(",", "."))
                    if not math.isfinite(number) or number <= 0:
                        raise ValueError("Пороги должны быть конечными положительными числами")
                    value = str(number)
                db.execute("UPDATE settings SET value = ? WHERE key = ?", (value, key))
            # Thresholds changed: rebuild stored anomalies for every device.
            from .anomalies import recompute_device_anomalies

            for row in db.execute("SELECT id FROM devices").fetchall():
                recompute_device_anomalies(db, row["id"])
            db.commit()
            flash("Настройки сохранены, аномалии пересчитаны.", "success")
        except ValueError as exc:
            db.rollback()
            flash(f"Ошибка настроек: {exc}", "error")
    rows = db.execute("SELECT key, value FROM settings ORDER BY key").fetchall()
    return render_template("admin_settings.html", settings={r["key"]: r["value"] for r in rows})


@bp.route("/report")
@admin_required
def report():
    db = get_db()
    summary = db.execute(
        """SELECT COUNT(*) AS devices, COALESCE(SUM(reading_count), 0) AS readings FROM (
                 SELECT d.id, (SELECT COUNT(*) FROM readings r WHERE r.device_id = d.id) AS reading_count
                 FROM devices d)"""
    ).fetchone()
    per_user = db.execute(
        """SELECT u.username, u.role, COUNT(DISTINCT d.id) AS devices,
                  COUNT(r.id) AS readings
           FROM users u
           LEFT JOIN devices d ON d.owner_id = u.id
           LEFT JOIN readings r ON r.device_id = d.id
           GROUP BY u.id ORDER BY readings DESC"""
    ).fetchall()
    anomalies = db.execute(
        """SELECT a.*, r.value, r.reading_at, d.serial, u.username
           FROM anomalies a
           JOIN readings r ON r.id = a.reading_id
           JOIN devices d ON d.id = r.device_id
           JOIN users u ON u.id = r.user_id
           ORDER BY a.created_at DESC LIMIT 100"""
    ).fetchall()
    return render_template(
        "admin_report.html", summary=summary, per_user=per_user, anomalies=anomalies
    )


@bp.route("/report.csv")
@admin_required
def report_csv():
    db = get_db()
    per_user = db.execute(
        """SELECT u.username, u.role, COUNT(DISTINCT d.id) AS devices,
                  COUNT(r.id) AS readings
           FROM users u
           LEFT JOIN devices d ON d.owner_id = u.id
           LEFT JOIN readings r ON r.device_id = d.id
           GROUP BY u.id ORDER BY readings DESC"""
    ).fetchall()
    anomalies = db.execute(
        """SELECT a.kind, a.severity, a.message, a.created_at,
                  d.serial, u.username, r.reading_at, r.value
           FROM anomalies a
           JOIN readings r ON r.id = a.reading_id
           JOIN devices d ON d.id = r.device_id
           JOIN users u ON u.id = r.user_id
           ORDER BY a.created_at DESC"""
    ).fetchall()

    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["СВОДНЫЙ ОТЧЁТ"])
    writer.writerow(["Пользователь", "Роль", "Приборов", "Показаний"])
    for row in per_user:
        writer.writerow([row["username"], row["role"], row["devices"], row["readings"]])
    writer.writerow([])
    writer.writerow(["АНОМАЛИИ"])
    writer.writerow(["Дата", "Пользователь", "Прибор", "Показание", "Тип", "Важность", "Сообщение"])
    for row in anomalies:
        writer.writerow(
            [
                row["created_at"],
                row["username"],
                row["serial"],
                row["value"],
                row["kind"],
                row["severity"],
                row["message"],
            ]
        )
    data = "\ufeff" + out.getvalue()
    return Response(
        data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="summary_report.csv"'},
    )
