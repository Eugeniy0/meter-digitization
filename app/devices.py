"""Device catalogue CRUD."""

from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from . import get_db
from .security import current_user, login_required, visible_device

bp = Blueprint("devices", __name__)


@bp.route("/devices")
@login_required
def list_devices():
    user = current_user()
    db = get_db()
    if user["role"] == "admin":
        devices = db.execute(
            """SELECT d.*, u.username AS owner_name,
                      (SELECT COUNT(*) FROM readings r WHERE r.device_id = d.id) AS reading_count
               FROM devices d JOIN users u ON u.id = d.owner_id
               ORDER BY d.id DESC"""
        ).fetchall()
        stats = db.execute(
            """SELECT (SELECT COUNT(*) FROM devices) AS devices,
                      (SELECT COUNT(*) FROM readings) AS readings,
                      (SELECT COUNT(*) FROM anomalies) AS anomalies,
                      (SELECT COUNT(*) FROM users) AS users"""
        ).fetchone()
    else:
        devices = db.execute(
            """SELECT d.*, u.username AS owner_name,
                      (SELECT COUNT(*) FROM readings r WHERE r.device_id = d.id) AS reading_count
               FROM devices d JOIN users u ON u.id = d.owner_id
               WHERE d.owner_id = ? ORDER BY d.id DESC""",
            (user["id"],),
        ).fetchall()
        stats = db.execute(
            """SELECT (SELECT COUNT(*) FROM devices WHERE owner_id = :uid) AS devices,
                      (SELECT COUNT(*) FROM readings r JOIN devices d ON d.id = r.device_id
                       WHERE d.owner_id = :uid) AS readings,
                      (SELECT COUNT(*) FROM anomalies a JOIN readings r ON r.id = a.reading_id
                       JOIN devices d ON d.id = r.device_id WHERE d.owner_id = :uid) AS anomalies,
                      0 AS users""",
            {"uid": user["id"]},
        ).fetchone()
    return render_template("devices.html", devices=devices, stats=stats)


def _form_payload(form, owner_id=None):
    kind = form.get("kind", "").strip()
    if kind not in ("water", "electricity"):
        raise ValueError("Тип прибора должен быть «вода» или «электроэнергия»")
    serial = form.get("serial", "").strip()
    location = form.get("location", "").strip()
    if not serial or not location:
        raise ValueError("Заполните заводской номер и место установки")
    try:
        digits = int(form.get("digits", 6))
        dials = int(form.get("dials", 1))
    except (TypeError, ValueError) as exc:
        raise ValueError("Разрядность и число циферблатов должны быть числами") from exc
    if not (1 <= digits <= 12) or not (1 <= dials <= 12):
        raise ValueError("Разрядность и число циферблатов — от 1 до 12")
    return kind, serial, location, digits, dials, owner_id


@bp.route("/devices/new", methods=["GET", "POST"])
@login_required
def new_device():
    if request.method == "POST":
        try:
            kind, serial, location, digits, dials, _ = _form_payload(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template("device_form.html", device={})
        db = get_db()
        db.execute(
            """INSERT INTO devices(owner_id, kind, serial, location, digits, dials)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (current_user()["id"], kind, serial, location, digits, dials),
        )
        db.commit()
        flash("Прибор добавлен.", "success")
        return redirect(url_for("devices.list_devices"))
    return render_template("device_form.html", device={})


@bp.route("/devices/<int:device_id>/edit", methods=["GET", "POST"])
@login_required
def edit_device(device_id: int):
    device = visible_device(device_id)
    if device is None:
        abort(404)
    if request.method == "POST":
        try:
            kind, serial, location, digits, dials, _ = _form_payload(request.form)
        except ValueError as exc:
            flash(str(exc), "error")
            return render_template("device_form.html", device=device)
        db = get_db()
        db.execute(
            """UPDATE devices SET kind=?, serial=?, location=?, digits=?, dials=?
               WHERE id=?""",
            (kind, serial, location, digits, dials, device_id),
        )
        db.commit()
        flash("Данные прибора обновлены.", "success")
        return redirect(url_for("devices.list_devices"))
    return render_template("device_form.html", device=device)


@bp.route("/devices/<int:device_id>/delete", methods=["POST"])
@login_required
def delete_device(device_id: int):
    device = visible_device(device_id)
    if device is None:
        abort(404)
    db = get_db()
    db.execute("DELETE FROM devices WHERE id = ?", (device_id,))
    db.commit()
    flash("Прибор и его история удалены.", "success")
    return redirect(url_for("devices.list_devices"))
