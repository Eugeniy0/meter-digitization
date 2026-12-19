"""Measure recognition quality on labelled sample photos.

Put photos into samples/ and describe them in samples/labels.json:

    {
      "meter_1.jpg": {"kind": "water", "digits": 6, "dials": 1, "value": 123},
      "meter_2.jpg": {"kind": "electricity", "digits": 5, "value": 289.5}
    }

Run: python scripts/eval_samples.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.recognition import recognize  # noqa: E402

SAMPLES = ROOT / "samples"
LABELS = SAMPLES / "labels.json"


def main() -> int:
    if not LABELS.exists():
        print(f"Нет файла разметки: {LABELS}")
        return 1
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    total = exact = digit_hits = digit_total = 0
    for name, meta in sorted(labels.items()):
        path = SAMPLES / name
        if not path.exists():
            print(f"{name}: файл не найден, пропуск")
            continue
        expected = meta["value"]
        result = recognize(path, digits=int(meta.get("digits", 6)), dials=int(meta.get("dials", 1)))
        got = result["value"]
        total += 1
        ok = got is not None and abs(float(got) - float(expected)) < 1e-6
        exact += int(ok)
        exp_digits = str(int(float(expected)))
        got_digits = "" if got is None else str(int(float(got)))
        for a, b in zip(exp_digits, got_digits):
            digit_total += 1
            digit_hits += int(a == b)
        mark = "OK  " if ok else "FAIL"
        print(
            f"{mark} {name}: ожидалось {expected}, получено {got} "
            f"(text={result['text']!r}, conf={result['confidence']}, {result['method']})"
        )
    if total:
        print(f"\nТочно распознано: {exact}/{total} ({exact / total:.0%})")
        if digit_total:
            print(f"Совпадение цифр: {digit_hits}/{digit_total} ({digit_hits / digit_total:.0%})")
    return 0 if exact == total else 2


if __name__ == "__main__":
    raise SystemExit(main())
