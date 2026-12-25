"""Plain-Python business helpers used by dashboard and tests."""

from __future__ import annotations

from datetime import datetime


def consumption_series(readings) -> list[dict]:
    """Return consumption values between consecutive readings."""
    result = []
    previous = None
    for row in readings:
        value = float(row["value"])
        if previous is not None:
            result.append(
                {
                    "date": row["reading_at"],
                    "consumption": float(f"{value - previous:.12g}"),
                    "value": value,
                }
            )
        previous = value
    return result


def allowed_period(start: str, end: str, min_hours: float, max_days: float) -> tuple[bool, float]:
    fmt = "%Y-%m-%dT%H:%M"
    a = datetime.strptime(start, fmt)
    b = datetime.strptime(end, fmt)
    hours = (b - a).total_seconds() / 3600
    return min_hours <= hours <= max_days * 24, hours
