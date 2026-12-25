"""Dashboard, reading upload, manual correction and history."""

from __future__ import annotations

import math
import re
from datetime import datetime
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

from . import get_db
from .anomalies import recompute_device_anomalies
from .api import save_upload
from .recognition import recognize
from .reports import consumption_series
from .security import current_user, login_required, visible_device

bp = Blueprint("dashboard", __name__)

_IMAGE_PATH_RE = re.compile(r"^uploads/[A-Za-z0-9._-]+\.(?:jpg|jpeg|png|webp)$", re.IGNORECASE)
MAX_BATCH_ROWS = 100


def _clean_image_path(value: str | None) -> str | None:
    """Accept only paths produced by save_upload (data/uploads/<file>)."""
    raw = (value or "").strip().replace("\\", "/")
    return raw if _IMAGE_PATH_RE.match(raw) else None


def _clean_original(raw: str) -> float | None:
    text = (raw or "").strip().replace(",", ".")
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) and number >= 0 else None


@bp.route("/")
@login_required
def index():
    return redirect(url_for("devices.list_devices"))


def _parse_date(value: str) -> str:
    value = value.strip().replace("Z", "")
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).strftime("%Y-%m-%dT%H:%M")
        except ValueError:
            continue
    raise ValueError("Неверный формат даты")


@bp.route("/devices/<int:device_id>/readings/new", methods=["GET", "POST"])
@login_required
def new_reading(device_id: int):
    device = visible_device(device_id)
    if device is None:
        abort(404)

    recognized = None
    image_rel = None
    db = get_db()

    if request.method == "POST":
        photo = request.files.get("photo")
        raw_value = request.form.get("value", "").strip().replace(",", ".")
        if photo and photo.filename:
            try:
                path = save_upload(photo, Path(current_app.config["UPLOAD_DIR"]))
                image_rel = str(path.relative_to(path.parent.parent)).replace("\\", "/")
                recognized = recognize(path, int(device["digits"]), int(device["dials"]))
            except (ValueError, OSError) as exc:
                flash(f"Ошибка обработки фото: {exc}", "error")
            else:
                if recognized["value"] is None:
                    flash(
                        "Автоматическое распознавание не удалось — введите значение вручную.",
                        "warning",
                    )
                if not raw_value:
                    # Шаг подтверждения: показать распознанное значение до сохранения.
                    return render_template(
                        "reading_form.html",
                        device=device,
                        recognized=recognized,
                        image_path=image_rel,
                        defaults=request.form,
                        now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
                    )
        elif request.form.get("image_path"):
            image_rel = _clean_image_path(request.form["image_path"])

        if not raw_value:
            flash("Введите значение показания или приложите фотографию циферблата.", "error")
            return render_template(
                "reading_form.html",
                device=device,
                recognized=recognized,
                image_path=image_rel,
                defaults=request.form,
                now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
            )
        try:
            value = float(raw_value)
            if not math.isfinite(value) or value < 0:
                raise ValueError("Значение должно быть конечным неотрицательным числом")
            reading_at = _parse_date(request.form.get("reading_at", ""))
        except ValueError as exc:
            flash(str(exc) or "Введите числовое значение", "error")
            return render_template(
                "reading_form.html",
                device=device,
                recognized=recognized,
                image_path=image_rel,
                defaults=request.form,
                now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
            )

        original = _clean_original(request.form.get("original_value", ""))
        if original is None and recognized and recognized["value"] is not None:
            original = float(recognized["value"])
        manually = 1 if original is not None and abs(original - value) > 1e-9 else 0

        note = request.form.get("note", "").strip()

        cursor = db.execute(
            """INSERT INTO readings(device_id, user_id, reading_at, value, original_value,
                                     manually_edited, image_path, note)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                device_id,
                current_user()["id"],
                reading_at,
                value,
                original,
                manually,
                image_rel,
                note,
            ),
        )
        reading_id = cursor.lastrowid
        recompute_device_anomalies(db, device_id, notify=True)
        found = db.execute(
            "SELECT COUNT(*) FROM anomalies WHERE reading_id = ?", (reading_id,)
        ).fetchone()[0]
        db.commit()
        if found:
            flash(f"Показание сохранено. Обнаружено аномалий: {found}.", "warning")
        else:
            flash("Показание сохранено.", "success")
        return redirect(url_for("dashboard.history", device_id=device_id))

    return render_template(
        "reading_form.html",
        device=device,
        recognized=None,
        image_path=None,
        defaults={},
        now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
    )


@bp.route("/devices/<int:device_id>/readings/batch", methods=["GET", "POST"])
@login_required
def batch_readings(device_id: int):
    device = visible_device(device_id)
    if device is None:
        abort(404)
    db = get_db()
    rows: list[dict] = []

    if request.method == "POST":
        action = request.form.get("action", "recognize")
        if action == "recognize":
            files = [f for f in request.files.getlist("photos") if f and f.filename]
            if not files:
                flash("Выберите одно или несколько изображений.", "error")
            for upload in files:
                try:
                    path = save_upload(upload, Path(current_app.config["UPLOAD_DIR"]))
                    image_rel = str(path.relative_to(path.parent.parent)).replace("\\", "/")
                    result = recognize(path, int(device["digits"]), int(device["dials"]))
                except (ValueError, OSError) as exc:
                    rows.append(
                        {"file": upload.filename, "text": "", "value": "", "original": "",
                         "image_path": "", "status": f"Ошибка: {exc}", "ok": False}
                    )
                    continue
                rows.append(
                    {
                        "file": upload.filename,
                        "text": result.get("text", ""),
                        "value": "" if result["value"] is None else result["value"],
                        "original": "" if result["value"] is None else result["value"],
                        "image_path": image_rel,
                        "status": "Распознано" if result["value"] is not None
                        else (result.get("error") or "Не распознано"),
                        "ok": result["value"] is not None,
                    }
                )
        elif action == "save":
            try:
                row_count = int(request.form.get("row_count", "0"))
            except ValueError:
                row_count = 0
            row_count = max(0, min(row_count, MAX_BATCH_ROWS))
            saved = 0
            skipped = 0
            for i in range(row_count):
                if request.form.get(f"keep_{i}") != "1":
                    continue
                raw = request.form.get(f"value_{i}", "").strip().replace(",", ".")
                if not raw:
                    skipped += 1
                    continue
                try:
                    value = float(raw)
                    if not math.isfinite(value) or value < 0:
                        raise ValueError
                    reading_at = _parse_date(request.form.get(f"date_{i}", ""))
                except ValueError:
                    skipped += 1
                    continue
                original = _clean_original(request.form.get(f"original_{i}", ""))
                # A row typed by hand (nothing was recognized) is a manual edit too.
                manually = 1 if original is None or abs(original - value) > 1e-9 else 0
                db.execute(
                    """INSERT INTO readings(device_id, user_id, reading_at, value, original_value,
                                             manually_edited, image_path, note)
                       VALUES (?, ?, ?, ?, ?, ?, ?, '')""",
                    (
                        device_id,
                        current_user()["id"],
                        reading_at,
                        value,
                        original,
                        manually,
                        _clean_image_path(request.form.get(f"image_{i}")),
                    ),
                )
                saved += 1
            recompute_device_anomalies(db, device_id, notify=True)
            db.commit()
            message = f"Сохранено показаний: {saved}."
            if skipped:
                message += f" Пропущено (нет значения или неверная дата): {skipped}."
            flash(message, "success" if saved else "warning")
            return redirect(url_for("dashboard.history", device_id=device_id))

    return render_template(
        "batch_form.html",
        device=device,
        rows=rows,
        now=datetime.now().strftime("%Y-%m-%dT%H:%M"),
    )


@bp.route("/devices/<int:device_id>/history")
@login_required
def history(device_id: int):
    device = visible_device(device_id)
    if device is None:
        abort(404)
    db = get_db()
    readings = db.execute(
        """SELECT r.*, a.message AS anomaly_message, a.kind AS anomaly_kind,
                  a.severity AS anomaly_severity
           FROM readings r
           LEFT JOIN anomalies a ON a.reading_id = r.id
           WHERE r.device_id = ? ORDER BY r.reading_at, r.id""",
        (device_id,),
    ).fetchall()
    series = consumption_series(readings)
    return render_template("history.html", device=device, readings=readings, series=series)


@bp.route("/devices/<int:device_id>/readings/<int:reading_id>", methods=["POST"])
@login_required
def correct_reading(device_id: int, reading_id: int):
    device = visible_device(device_id)
    if device is None:
        abort(404)
    db = get_db()
    reading = db.execute(
        "SELECT * FROM readings WHERE id = ? AND device_id = ?", (reading_id, device_id)
    ).fetchone()
    if reading is None:
        abort(404)
    try:
        value = float(request.form.get("value", "").replace(",", "."))
        if not math.isfinite(value) or value < 0:
            raise ValueError
    except ValueError:
        flash("Некорректное значение.", "error")
        return redirect(url_for("dashboard.history", device_id=device_id))
    original = reading["original_value"]
    if original is None:
        original = reading["value"]
    db.execute(
        """UPDATE readings SET value = ?, original_value = ?, manually_edited = 1
           WHERE id = ?""",
        (value, original, reading_id),
    )
    recompute_device_anomalies(db, device_id, notify=True)
    db.commit()
    flash("Показание скорректировано; исходное значение сохранено.", "success")
    return redirect(url_for("dashboard.history", device_id=device_id))


@bp.route("/notifications")
@login_required
def notifications():
    db = get_db()
    user = current_user()
    if user["role"] == "admin":
        rows = db.execute(
            """SELECT n.*, d.serial FROM notifications n
               JOIN readings r ON r.id = n.reading_id
               JOIN devices d ON d.id = r.device_id
               ORDER BY n.created_at DESC LIMIT 100"""
        ).fetchall()
    else:
        rows = db.execute(
            """SELECT n.*, d.serial FROM notifications n
               JOIN readings r ON r.id = n.reading_id
               JOIN devices d ON d.id = r.device_id
               WHERE d.owner_id = ? ORDER BY n.created_at DESC LIMIT 100""",
            (user["id"],),
        ).fetchall()
        db.execute(
            """UPDATE notifications SET is_read = 1 WHERE is_read = 0
               AND reading_id IN (
                   SELECT r.id FROM readings r JOIN devices d ON d.id = r.device_id
                   WHERE d.owner_id = ?
               )""",
            (user["id"],),
        )
    db.commit()
    return render_template("notifications.html", notifications=rows)
