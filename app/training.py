"""Admin page for labelling meter photos and retraining the digit model."""

from __future__ import annotations

import json
import math
import os
import secrets
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from flask import Blueprint, flash, redirect, render_template, request, url_for

from . import BASE_DIR
from .security import admin_required

bp = Blueprint("training", __name__, url_prefix="/training")

SAMPLES = BASE_DIR / "samples"
LABELS = SAMPLES / "labels.json"
ALLOWED = {".jpg", ".jpeg", ".png", ".webp"}


def _load_labels() -> dict:
    if LABELS.exists():
        try:
            return json.loads(LABELS.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def _save_labels(labels: dict) -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    LABELS.write_text(json.dumps(labels, ensure_ascii=False, indent=2), encoding="utf-8")


def _rows() -> list[dict]:
    return [
        {
            "name": name,
            "value": meta.get("value"),
            "digits": meta.get("digits"),
            "kind": meta.get("kind", ""),
            "exists": (SAMPLES / name).exists(),
        }
        for name, meta in sorted(_load_labels().items())
    ]


@bp.route("/")
@admin_required
def index():
    return render_template("training.html", rows=_rows(), output=None)


@bp.route("/upload", methods=["POST"])
@admin_required
def upload():
    raw = request.form.get("value", "").strip().replace(",", ".")
    try:
        number = float(raw)
        digits = int(request.form.get("digits", "6"))
    except ValueError:
        flash("Укажите корректное значение (число) и разрядность.", "error")
        return redirect(url_for("training.index"))
    if not math.isfinite(number) or number < 0 or not (1 <= digits <= 12):
        flash("Значение должно быть конечным неотрицательным, разрядность — от 1 до 12.", "error")
        return redirect(url_for("training.index"))
    files = [f for f in request.files.getlist("photos") if f and f.filename]
    if not files:
        flash("Выберите хотя бы одно фото.", "error")
        return redirect(url_for("training.index"))

    kind = request.form.get("kind", "water")
    if kind not in ("water", "electricity"):
        kind = "water"
    labels = _load_labels()
    SAMPLES.mkdir(parents=True, exist_ok=True)
    saved = 0
    for upload_file in files:
        ext = Path(upload_file.filename).suffix.lower()
        if ext not in ALLOWED:
            continue
        name = f"upload_{datetime.now():%Y%m%d_%H%M%S}_{secrets.token_hex(4)}{ext}"
        upload_file.save(SAMPLES / name)
        labels[name] = {
            "kind": kind,
            "digits": digits,
            "dials": 1,
            "value": number,
        }
        saved += 1
    _save_labels(labels)
    if saved:
        flash(f"Сохранено фото: {saved}. Значение {number:.10g} привязано к ним.", "success")
    else:
        flash("Ни один файл не принят (нужны JPG, PNG или WEBP).", "error")
    return redirect(url_for("training.index"))


def _run(args: list[str], timeout: int = 600) -> tuple[int, str]:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    try:
        proc = subprocess.run(
            args,
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return 1, f"Команда не завершилась за {timeout} с."
    output = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    return proc.returncode, output


@bp.route("/train", methods=["POST"])
@admin_required
def train_model():
    code, output = _run([sys.executable, str(BASE_DIR / "scripts" / "train_digit_model.py")])
    if code == 0:
        flash("Модель обучена.", "success")
        _, evaluation = _run([sys.executable, str(BASE_DIR / "scripts" / "eval_samples.py")])
        output += "\n\n=== Точность на размеченных фото ===\n" + evaluation
    else:
        flash("Обучение завершилось ошибкой — смотрите журнал ниже.", "error")
    return render_template("training.html", rows=_rows(), output=output.strip()[-6000:])


@bp.route("/delete", methods=["POST"])
@admin_required
def delete_sample():
    name = request.form.get("name", "")
    labels = _load_labels()
    if name in labels and Path(name).name == name:
        labels.pop(name)
        _save_labels(labels)
        photo = SAMPLES / name
        if photo.exists():
            photo.unlink()
        flash(f"Образец {name} удалён.", "success")
    return redirect(url_for("training.index"))
