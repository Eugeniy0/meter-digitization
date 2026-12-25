"""CSV and Excel export of meter history."""

from __future__ import annotations

import csv
import io
import re

from flask import Blueprint, Response, abort
from openpyxl import Workbook
from openpyxl.styles import Font

from . import get_db
from .security import login_required, visible_device

bp = Blueprint("exports", __name__)

HEADERS = [
    "Дата снятия",
    "Значение",
    "Расход",
    "Исходное значение",
    "Ручная правка",
    "Примечание",
    "Аномалии",
]


def _num(value):
    """Render whole numbers without a trailing .0, keep fractions intact."""
    number = float(value)
    return int(number) if number.is_integer() else number


def rows_for(device_id: int):
    db = get_db()
    readings = db.execute(
        """SELECT r.*,
                  (SELECT GROUP_CONCAT(a.message, '; ') FROM anomalies a
                   WHERE a.reading_id = r.id) AS anomaly_text
           FROM readings r WHERE r.device_id = ? ORDER BY r.reading_at, r.id""",
        (device_id,),
    ).fetchall()
    previous = None
    rows = []
    for r in readings:
        value = float(r["value"])
        consumption = "" if previous is None else float(f"{value - previous:.12g}")
        rows.append(
            [
                r["reading_at"],
                _num(value),
                _num(consumption) if consumption != "" else "",
                _num(r["original_value"]) if r["original_value"] is not None else "",
                "да" if r["manually_edited"] else "нет",
                r["note"] or "",
                r["anomaly_text"] or "",
            ]
        )
        previous = value
    return rows


@bp.route("/devices/<int:device_id>/export.<fmt>")
@login_required
def export(device_id: int, fmt: str):
    if visible_device(device_id) is None:
        abort(404)
    if fmt not in ("csv", "xlsx"):
        abort(404)
    device = get_db().execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
    rows = rows_for(device_id)
    # HTTP headers are latin-1: keep only ASCII characters in the file name.
    safe_serial = re.sub(r"[^A-Za-z0-9_-]+", "_", device["serial"]).strip("_-")
    safe_serial = safe_serial[:60] or "device"

    if fmt == "csv":
        out = io.StringIO(newline="")
        writer = csv.writer(out, delimiter=";")
        writer.writerow(HEADERS)
        writer.writerows(rows)
        data = "\ufeff" + out.getvalue()
        return Response(
            data,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="readings_{safe_serial}.csv"'},
        )

    wb = Workbook()
    ws = wb.active
    ws.title = "Показания"
    ws.append(HEADERS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for row in rows:
        ws.append(row)
    for column, width in zip("ABCDEFG", (22, 14, 12, 20, 16, 30, 48)):
        ws.column_dimensions[column].width = width
    out = io.BytesIO()
    wb.save(out)
    return Response(
        out.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="readings_{safe_serial}.xlsx"'
        },
    )
