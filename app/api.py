"""JSON API: recognition endpoint and mobile upload support."""

from __future__ import annotations

import secrets
from datetime import datetime
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, abort

from .recognition import recognize
from .security import current_user, login_required, visible_device

bp = Blueprint("api", __name__, url_prefix="/api")

ALLOWED = {".jpg": "jpg", ".jpeg": "jpg", ".png": "png", ".webp": "webp"}


def save_upload(file_storage, upload_dir: Path) -> Path:
    ext = Path(file_storage.filename or "").suffix.lower()
    if ext not in ALLOWED:
        raise ValueError("Разрешены файлы JPG, PNG и WEBP")
    name = f"{datetime.now():%Y%m%d_%H%M%S}_{secrets.token_hex(6)}{ext}"
    path = upload_dir / name
    file_storage.save(path)
    return path


@bp.route("/devices/<int:device_id>/recognize", methods=["POST"])
@login_required
def recognize_photo(device_id: int):
    device = visible_device(device_id)
    if device is None:
        abort(404)
    upload = request.files.get("photo")
    if upload is None or not upload.filename:
        return jsonify({"error": "Фотография не загружена"}), 400
    try:
        path = save_upload(upload, Path(current_app.config["UPLOAD_DIR"]))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except OSError as exc:
        return jsonify({"error": f"Не удалось сохранить файл: {exc}"}), 500
    try:
        result = recognize(path, digits=int(device["digits"]), dials=int(device["dials"]))
        result["image_path"] = str(path.relative_to(path.parent.parent)).replace("\\", "/")
        if result["value"] is None:
            result["error"] = result.get("error", "Не удалось распознать показание")
        return jsonify(result), 200 if result["value"] is not None else 422
    except (ValueError, OSError) as exc:
        return jsonify({"error": str(exc)}), 422
