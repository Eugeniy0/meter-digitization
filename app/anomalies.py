"""Anomaly detection for meter readings."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable

bp = None  # pure business module invoked from dashboard; no routes


GROWTH_KEY = "growth_percent"
MIN_INTERVAL_KEY = "min_interval_hours"
MAX_INTERVAL_KEY = "max_interval_days"


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    try:
        return obj[key]
    except (KeyError, IndexError, TypeError):
        return default


def _parse_dt(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value
    text = str(value).replace("Z", "+00:00").replace(" ", "T")
    return datetime.fromisoformat(text)


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Некорректное числовое значение: {value!r}") from exc


def settings_dict(settings: Iterable[Any]) -> dict[str, float]:
    result = {
        GROWTH_KEY: 30.0,
        MIN_INTERVAL_KEY: 1.0,
        MAX_INTERVAL_KEY: 120.0,
    }
    for item in settings:
        key = _get(item, "key")
        value = _get(item, "value")
        try:
            result[key] = float(str(value).replace(",", "."))
        except (TypeError, ValueError):
            continue
    return result


def detect_anomalies(
    previous: Any | None,
    current: Any,
    settings: dict[str, float] | Iterable[Any],
) -> list[dict[str, str]]:
    """Return anomaly records for a new reading.

    ``previous`` and ``current`` may be sqlite Rows or dicts with keys
    ``value`` and ``reading_at``/``created_at``. ``settings`` may be a dict or
    an iterable of settings rows.
    """
    if not isinstance(settings, dict):
        settings = settings_dict(settings)

    value = _as_float(_get(current, "value", _get(current, "original_value")))
    if value < 0:
        raise ValueError("Показание не может быть отрицательным")
    if previous is None:
        return []
    prev_value = _as_float(_get(previous, "value", _get(previous, "original_value")))

    def dt(obj: Any) -> datetime:
        raw = _get(obj, "reading_at") or _get(obj, "created_at")
        if raw is None:
            raise ValueError("Отсутствует дата показания")
        return _parse_dt(raw)

    prev_dt = dt(previous)
    curr_dt = dt(current)
    hours = (curr_dt - prev_dt).total_seconds() / 3600.0
    if hours < 0:
        return [
            {
                "kind": "date_order",
                "severity": "danger",
                "message": "Дата нового показания раньше предыдущего.",
            }
        ]

    result: list[dict[str, str]] = []
    if value < prev_value:
        result.append(
            {
                "kind": "decrease",
                "severity": "danger",
                "message": (
                    f"Показание уменьшилось: {prev_value:.10g} → {value:.10g}. "
                    "Проверьте правильность ввода."
                ),
            }
        )
        return result

    growth_limit = float(settings.get(GROWTH_KEY, 30.0))
    interval_min = float(settings.get(MIN_INTERVAL_KEY, 1.0))
    interval_max = float(settings.get(MAX_INTERVAL_KEY, 120.0)) * 24.0

    if hours < interval_min:
        result.append(
            {
                "kind": "interval_short",
                "severity": "warning",
                "message": (
                    f"Слишком короткий интервал: {hours:.1f} ч "
                    f"(норма от {interval_min:g} ч)."
                ),
            }
        )
    if hours > interval_max:
        result.append(
            {
                "kind": "interval_long",
                "severity": "warning",
                "message": (
                    f"Пропуск периода: {hours / 24:.1f} дн. "
                    f"(допустимо {interval_max / 24:g} дн.)."
                ),
            }
        )

    if prev_value > 0:
        ratio = (value - prev_value) / prev_value * 100.0
        norm_hours = max(hours, interval_min)
        threshold = growth_limit * (norm_hours / 24.0) ** 0.6
        if ratio > threshold:
            result.append(
                {
                    "kind": "growth_spike",
                    "severity": "warning" if ratio < threshold * 2 else "danger",
                    "message": (
                        f"Резкий рост потребления: +{ratio:.1f}% "
                        "относительно предыдущего показания."
                    ),
                }
            )
    return result


NOTIFICATION_TITLE = "Обнаружена аномалия"


def recompute_device_anomalies(db, device_id: int, notify: bool = False) -> list[dict]:
    """Recompute stored anomalies and notifications for a whole device.

    Anomalies are derived data: after a reading is added or corrected they are
    rebuilt from the ordered history so no stale badges remain. Returns newly
    added or changed anomaly events; when ``notify`` is true they are emailed.
    """
    settings = {
        row["key"]: row["value"] for row in db.execute("SELECT key, value FROM settings")
    }
    old_anomalies = {
        row["reading_id"]: (row["kind"], row["message"])
        for row in db.execute(
            """SELECT a.reading_id, a.kind, a.message FROM anomalies a
               JOIN readings r ON r.id = a.reading_id WHERE r.device_id = ?""",
            (device_id,),
        )
    }
    readings = db.execute(
        """SELECT id, value, reading_at FROM readings
           WHERE device_id = ? ORDER BY reading_at, id""",
        (device_id,),
    ).fetchall()
    previous = None
    new_events: list[dict] = []
    for reading in readings:
        found = detect_anomalies(previous, reading, settings)
        db.execute("DELETE FROM anomalies WHERE reading_id = ?", (reading["id"],))
        db.execute(
            "DELETE FROM notifications WHERE reading_id = ? AND title = ?",
            (reading["id"], NOTIFICATION_TITLE),
        )
        if found:
            # The schema stores one anomaly row per reading: merge them.
            order = {"info": 0, "warning": 1, "danger": 2}
            severity = max(found, key=lambda a: order.get(a["severity"], 0))["severity"]
            kinds = sorted({a["kind"] for a in found})
            kind = kinds[0] if len(kinds) == 1 else "combined"
            message = "; ".join(dict.fromkeys(a["message"] for a in found))
            db.execute(
                """INSERT INTO anomalies(reading_id, kind, severity, message)
                   VALUES (?, ?, ?, ?)""",
                (reading["id"], kind, severity, message),
            )
            db.execute(
                "INSERT INTO notifications(reading_id, title, message) VALUES (?, ?, ?)",
                (reading["id"], NOTIFICATION_TITLE, message),
            )
            if old_anomalies.get(reading["id"]) != (kind, message):
                new_events.append(
                    {
                        "reading_at": reading["reading_at"],
                        "value": reading["value"],
                        "message": message,
                        "kind": kind,
                    }
                )
        previous = reading
    if notify and new_events:
        from .mailer import notify_anomaly

        notify_anomaly(db, device_id, new_events)
    return new_events
