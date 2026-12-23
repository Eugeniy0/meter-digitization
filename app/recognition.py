"""Recognition of meter dial values from photographs.

Several engines vote on the reading: RapidOCR (ONNX, if installed),
Tesseract on the detected roller windows and on the whole image, and a small
digit classifier. The most plausible numeric sequence of the expected length
wins. When no OCR engine is available, contour-based digit segmentation is
the fallback.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

bp = None  # recognition is called from dashboard/api, it has no routes

_DIGITS = "0123456789"

_RAPID_ENGINE = None


def _split_reading(text: str, digits: int) -> tuple[str, float]:
    """Split a recognized value by the configured integer-digit count.

    Extra digits on the right are the fractional part: with 6 integer digits
    the LCD value 1175697 means 117569.7, not 117569.
    """
    integer, _, fraction = text.partition(".")
    if len(integer) > digits:
        fraction = integer[digits:] + fraction
        integer = integer[:digits]
    combined = integer + (("." + fraction) if fraction else "")
    return combined, float(combined)


def _normalize_numeric(text: str) -> str:
    """Keep the decimal separator of LCD displays, drop units and letters."""
    # Drop a trailing unit such as "m3" or "kWh" so its digit is not counted.
    cleaned = re.sub(r"[A-Za-zА-Яа-яЁё]+\d*\s*$", "", text)
    match = re.search(r"\d+[.,]\d+", cleaned)
    if match:
        return match.group(0).replace(",", ".")
    return "".join(ch for ch in cleaned if ch.isdigit())


def _rapid_engine():
    """Lazy RapidOCR instance, or None when the package is not installed."""
    global _RAPID_ENGINE
    if _RAPID_ENGINE is None:
        try:
            from rapidocr_onnxruntime import RapidOCR

            _RAPID_ENGINE = RapidOCR()
        except Exception:
            _RAPID_ENGINE = False
    return _RAPID_ENGINE or None


def _rapid_variants(image: np.ndarray) -> list[tuple[str, float, tuple[int, int, int, int]]]:
    """Return (digits, score, bbox) tokens from RapidOCR.

    The 2x scale is only tried when the original scale found nothing usable:
    it doubles the runtime and rarely changes a clear reading.
    """
    engine = _rapid_engine()
    if engine is None:
        return []
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    results: list[tuple[str, float, tuple[int, int, int, int]]] = []
    for scale in (1, 2):
        prepared = (
            gray if scale == 1
            else cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        )
        try:
            items, _ = engine(prepared)
        except Exception:
            continue
        if not items:
            continue
        for item in items:
            box, text = item[0], str(item[1])
            try:
                score = float(item[2])
            except (TypeError, ValueError):
                score = 0.0
            digits = _normalize_numeric(text)
            if len(digits.replace(".", "")) < 3:
                continue
            # "18-162436", "123/45" and similar are serial numbers or specs,
            # not meter readings: they must not win the selection.
            if re.search(r"\d\s*[-/]\s*\d", text):
                score *= 0.5
            xs = [point[0] for point in box]
            ys = [point[1] for point in box]
            bbox = (
                int(min(xs) / scale),
                int(min(ys) / scale),
                int((max(xs) - min(xs)) / scale),
                int((max(ys) - min(ys)) / scale),
            )
            results.append((digits, score, bbox))
    return results


def _preprocess(image: np.ndarray, variant: int) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if variant == 0:
        return gray
    if variant == 1:
        return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    if variant == 2:
        return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    if variant == 3:
        return cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 9
        )
    scale = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    return cv2.threshold(scale, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


def _configure_tesseract() -> None:
    """Point pytesseract to the Tesseract binary on Windows when it is not on PATH."""
    import os
    import shutil

    import pytesseract

    if shutil.which("tesseract"):
        return
    if os.name == "nt":
        for candidate in (
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ):
            if Path(candidate).exists():
                pytesseract.pytesseract.tesseract_cmd = candidate
                return


def _ocr_variants(image: np.ndarray) -> list[str]:
    try:
        import pytesseract
    except ImportError:
        return []
    _configure_tesseract()
    results: list[str] = []
    for variant in (0, 1, 2):
        prepared = _preprocess(image, variant)
        for psm in (6, 7, 11):
            try:
                text = pytesseract.image_to_string(
                    prepared,
                    config=f"--psm {psm} -c tessedit_char_whitelist={_DIGITS}",
                )
            except Exception:
                continue
            groups = re.findall(r"\d+", text)
            results.extend(groups)
            # The roller window is often split by OCR into several groups:
            # keep the concatenation as an additional candidate.
            joined = "".join(groups)
            if joined and joined not in groups:
                results.append(joined)
    return results


def _cell_candidates(
    gray: np.ndarray, box: tuple[int, int, int, int], counts: tuple[int, ...]
) -> list[tuple[str, float]]:
    """Read a window cell by cell with the trained digit classifier."""
    from . import digit_model

    if not digit_model.available():
        return []
    x, y, w, h = box
    mx, my = max(1, int(w * 0.02)), max(1, int(h * 0.15))
    x, y, w, h = x + mx, y + my, w - 2 * mx, h - 2 * my
    if w <= 0 or h <= 0:
        return []
    results: list[tuple[str, float]] = []
    for n in counts:
        if n < 3:
            continue
        text, probs = "", []
        for i in range(n):
            left = int(round(x + i * w / n))
            right = int(round(x + (i + 1) * w / n))
            cell = gray[y:y + h, left:right]
            if cell.size == 0 or cell.shape[1] < 3:
                break
            ix = max(1, int(cell.shape[1] * 0.15))
            iy = max(1, int(cell.shape[0] * 0.08))
            cell = cell[iy:cell.shape[0] - iy, ix:cell.shape[1] - ix]
            digit, prob = digit_model.classify(cell)
            text += str(digit)
            probs.append(prob)
        if len(text) == n and probs:
            results.append((text, float(np.mean(probs))))
    return results


def _find_windows(gray: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Locate roller-window-like rectangles (wide, short, high contrast)."""
    h_img, w_img = gray.shape
    found: list[tuple[int, int, int, int]] = []
    for polarity in (cv2.THRESH_BINARY_INV, cv2.THRESH_BINARY):
        binary = cv2.threshold(gray, 0, 255, polarity + cv2.THRESH_OTSU)[1]
        closed = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if h < h_img * 0.02 or h > h_img * 0.30:
                continue
            if w < w_img * 0.12 or w > w_img * 0.98:
                continue
            if not (2.5 <= w / h <= 12):
                continue
            found.append((x, y, w, h))
    # de-duplicate overlapping boxes, keep the largest ones first
    found.sort(key=lambda b: b[2] * b[3], reverse=True)
    unique: list[tuple[int, int, int, int]] = []
    for box in found:
        x, y, w, h = box
        if any(
            abs(x - ux) < w * 0.5 and abs(y - uy) < h * 0.5
            for ux, uy, uw, uh in unique
        ):
            continue
        unique.append(box)
        if len(unique) >= 6:
            break
    return unique


def _ocr_window_variants(image: np.ndarray) -> list[str]:
    """OCR the detected roller windows at several scales and thresholds."""
    try:
        import pytesseract
    except ImportError:
        return []
    _configure_tesseract()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    results: list[str] = []
    for x, y, w, h in _find_windows(gray)[:3]:
        mx, my = int(w * 0.02), int(h * 0.15)
        crop = gray[y + my:y + h - my, x + mx:x + w - mx]
        if crop.size == 0 or crop.shape[0] < 8:
            continue
        for scale in (4,):
            big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            variants = [
                big,
                255 - cv2.threshold(big, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1],
            ]
            for prepared in variants:
                for psm in (6, 7, 11):
                    try:
                        text = pytesseract.image_to_string(
                            prepared,
                            config=f"--psm {psm} -c tessedit_char_whitelist={_DIGITS}",
                        )
                    except Exception:
                        continue
                    groups = re.findall(r"\d+", text)
                    results.extend(groups)
                    joined = "".join(groups)
                    if joined and joined not in groups:
                        results.append(joined)
    return results


def _contour_recognition(image: np.ndarray, digits: int) -> list[str]:
    """Segment individual printed digits by contours and build candidates."""
    results: list[str] = []
    for variant in (1, 2, 3):
        binary = _preprocess(image, variant)
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = []
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            if 8 <= h <= 220 and 4 <= w <= 100 and h > 1.4 * w:
                boxes.append((x, y, w, h))
        boxes.sort(key=lambda b: b[0])
        if not boxes:
            continue
        # Group boxes whose vertical centers are close (one row of digits).
        rows: list[list[tuple[int, int, int, int]]] = []
        for box in boxes:
            center = box[1] + box[3] / 2
            placed = False
            for row in rows:
                rcenter = sum(b[1] + b[3] / 2 for b in row) / len(row)
                if abs(center - rcenter) < 0.6 * max(b[3] for b in row):
                    row.append(box)
                    placed = True
                    break
            if not placed:
                rows.append([box])
        for row in rows:
            row.sort(key=lambda b: b[0])
            for group_size in (digits, digits + 1, max(1, digits - 1)):
                if len(row) >= group_size:
                    digits_found = []
                    for x, y, w, h in row[:group_size]:
                        crop = binary[y : y + h, x : x + w]
                        # Classify digit by normalized template matching on a
                        # small synthetic font rendered with OpenCV putText.
                        digits_found.append(_classify_digit(crop))
                    if all(d is not None for d in digits_found):
                        results.append("".join(digits_found))
    return results


def _classify_digit(crop: np.ndarray) -> str | None:
    if crop.size == 0:
        return None
    target = cv2.resize(crop, (24, 36), interpolation=cv2.INTER_AREA)
    best = None
    best_score = -1.0
    for digit in _DIGITS:
        template = np.zeros((36, 24), dtype=np.uint8)
        cv2.putText(template, digit, (2, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 255, 2, cv2.LINE_AA)
        score = float(np.mean((target > 127) == (template > 127)))
        if score > best_score:
            best_score = score
            best = digit
    return best if best_score > 0.68 else None


def load_image(path: str | Path) -> np.ndarray:
    """Read an image file, including paths with non-ASCII characters (Windows)."""
    data = np.frombuffer(Path(path).read_bytes(), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Не удалось прочитать изображение")
    return image


def recognize(path: str | Path, digits: int = 6, dials: int = 1) -> dict:
    """Return {'value': float|None, 'confidence': float, 'text': str, 'method': str}."""
    image = load_image(path)
    if image.shape[0] * image.shape[1] > 24_000_000:
        image = cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)

    def int_len(token) -> int:
        return len(token[0].split(".")[0])

    def pick(tokens):
        if not tokens:
            return None
        # Reading digits are usually the largest numbers on the meter. This is
        # a soft weight (not a hard cut): serials are sometimes printed larger.
        tallest = max(t[2][3] for t in tokens)

        def weight(token):
            height = token[2][3]
            return token[1] * (height / tallest) ** 0.5 * min(int_len(token), digits)

        exact = [t for t in tokens if int_len(t) == digits]
        near = [t for t in tokens if int_len(t) in (digits - 1, digits + 1)]
        if exact:
            pool = exact
        elif near:
            pool = near
        elif any(int_len(t) > digits for t in tokens):
            pool = [t for t in tokens if int_len(t) > digits]
        elif any("." in t[0] for t in tokens):
            # LCD meters often omit leading zeros, e.g. "35.77".
            pool = [t for t in tokens if "." in t[0]]
        else:
            # Last resort: a partially read window, e.g. 4 of 5 digits. It is
            # prefilled with low confidence and confirmed by the human.
            tolerant = [t for t in tokens if max(1, digits - 2) <= int_len(t) <= digits + 1]
            if not tolerant:
                return None
            pool = tolerant
        return max(pool, key=weight)

    def with_pattern(result, digits_count):
        """Mark unread positions with X, e.g. 43865X for a six-digit scale."""
        text = result.get("text", "")
        integer, _, fraction = text.partition(".")
        if len(integer) < digits_count:
            pattern = integer + "X" * (digits_count - len(integer))
        else:
            pattern = integer[:digits_count]
        if fraction:
            pattern += "." + fraction
        result["pattern"] = pattern
        return result

    def accept(token):
        text, score = token[0], token[1]
        exact = int_len(token) == digits
        text, value = _split_reading(text, digits)
        min_len = 1 if "." in text else max(1, digits - 2)
        # Inexact values need a higher score: better no prefill than a serial.
        if len(text.split(".")[0]) < min_len or score < (0.4 if exact else 0.5):
            return None
        return {
            "value": value,
            "confidence": round(min(1.0, score) * (1.0 if exact else 0.6), 3),
            "text": text,
            "method": "rapidocr",
        }

    def with_fraction(result, token):
        """Append the sub-dial window digits when the device has several dials."""
        if result is None or dials <= 1 or "." in result["text"]:
            return result
        mx, my, mw, mh = token[2]
        best = None
        for text, score, bbox in rapid:
            if bbox == token[2] or not text.isdigit() or len(text) > 4 or score < 0.5:
                continue
            x, y, w, h = bbox
            overlap = max(0, min(x + w, mx + mw) - max(x, mx))
            if overlap < 0.4 * min(w, mw):
                continue
            if not (my + mh * 0.5 <= y <= my + mh * 1.8):
                continue
            if best is None or score > best[1]:
                best = (text, score)
        if best is not None:
            # Join as plain digits: never invent a decimal separator that the
            # meter does not show.
            combined = result["text"] + best[0]
            result["text"] = combined
            result["value"] = float(combined)
        return result

    # 1) Strong engine: the largest digit token is the meter reading.
    rapid = _rapid_variants(image)
    token = pick(rapid)
    if token is None:
        # Rescue only: the trained digit classifier is less reliable than
        # RapidOCR, so it is used only when no OCR token fits at all.
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        for box in _find_windows(gray)[:4]:
            for text, conf in _cell_candidates(gray, box, (digits, digits + 1)):
                rapid.append((text, conf * 0.75, box))
        token = pick(rapid)
    if token is not None:
        result = accept(token)
        if result is not None:
            return with_pattern(with_fraction(result, token), digits)

    # 2) Tesseract ensemble on the detected window(s) and then the whole image.
    method = "tesseract"
    window_candidates = _ocr_window_variants(image)
    candidates = _ocr_variants(image)
    if not candidates and not window_candidates:
        candidates = _contour_recognition(image, digits)
        method = "contours"

    exact = [c for c in window_candidates if len(c) == digits]
    if not exact:
        exact = [c for c in candidates if len(c) == digits]
    pool = exact or window_candidates or candidates
    if not pool:
        return {
            "value": None,
            "confidence": 0.0,
            "text": "",
            "method": method,
            "error": "Не удалось распознать циферблаты на фотографии",
        }

    counts = Counter(pool)
    text, freq = counts.most_common(1)[0]
    confidence = min(1.0, freq / max(1, len(pool)) * (0.9 if exact else 0.65))
    if len(text) > 14:
        text = text[-digits:]
    # A short, uncertain fragment (e.g. one digit of six) is not a reading:
    # better to ask for manual input than to prefill a wrong value.
    if not exact and (len(text) < max(1, digits - 1) or confidence < 0.35):
        return {
            "value": None,
            "confidence": round(confidence, 3),
            "text": text,
            "method": method,
            "error": "Не удалось распознать циферблаты на фотографии",
        }
    return with_pattern(
        {
            "value": float(int(text)),
            "confidence": round(confidence, 3),
            "text": text,
            "method": method,
        },
        digits,
    )
