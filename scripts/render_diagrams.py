"""Render the project's diagrams as PNG images for Markdown / Word docs.

Usage: python scripts/render_diagrams.py
Needs: Pillow (already in requirements.txt). On Windows it uses Segoe UI,
on Linux DejaVu Sans; no Graphviz or browser is required.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"

W = 1840

INK = "#17203A"
MUTED = "#5B667F"
PRIMARY = "#3D5AFE"
PRIMARY_DARK = "#2C44C9"
SOFT = "#EEF2FF"
GREEN = "#128A55"
GREEN_SOFT = "#E4F7EE"
AMBER = "#A86200"
AMBER_SOFT = "#FFF3DE"
RED = "#C82644"
RED_SOFT = "#FDE9ED"
LINE = "#C7D0EA"
PAPER = "#FFFFFF"

FONT_FILES = {
    (False, False): [
        r"C:\Windows\Fonts\segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ],
    (True, False): [
        r"C:\Windows\Fonts\segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ],
    (False, True): [
        r"C:\Windows\Fonts\segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
    (True, True): [
        r"C:\Windows\Fonts\segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
}


def _font_path(bold: bool) -> str:
    for path in FONT_FILES[(bold, False)]:
        if Path(path).exists():
            return path
    raise RuntimeError("Не найден шрифт с поддержкой кириллицы")


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_font_path(bold), size)


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt, max_width: int) -> list[str]:
    lines: list[str] = []
    for raw in text.split("\n"):
        words = raw.split()
        if not words:
            lines.append("")
            continue
        line = words[0]
        for word in words[1:]:
            candidate = f"{line} {word}"
            if draw.textlength(candidate, font=fnt) <= max_width:
                line = candidate
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def draw_box(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    w: int,
    h: int,
    title: str,
    body: str = "",
    *,
    fill: str = PAPER,
    border: str = PRIMARY,
    title_color: str = INK,
    body_color: str = MUTED,
    title_size: int = 30,
    body_size: int = 25,
    radius: int = 22,
    accent: str | None = None,
) -> None:
    draw.rounded_rectangle(
        (x, y, x + w, y + h), radius=radius, fill=fill, outline=border, width=4
    )
    if accent:
        draw.rounded_rectangle(
            (x, y, x + w, y + 10), radius=5, fill=accent, outline=accent
        )
        draw.rectangle((x, y + 5, x + w, y + 10), fill=accent)
    def metrics(f):
        ascent, descent = f.getmetrics()
        return ascent + descent

    inner = w - 40
    chosen = None
    for scale in range(100, 59, -5):
        ts = max(17, round(title_size * scale / 100))
        bs = max(16, round(body_size * scale / 100))
        ft = font(ts, bold=True)
        fb = font(bs)
        title_lines = wrap(draw, title, ft, inner)
        body_lines = wrap(draw, body, fb, inner) if body else []
        title_lh = metrics(ft) + 4
        body_lh = metrics(fb) + 3
        gap = 8 if body_lines else 0
        total = len(title_lines) * title_lh + gap + len(body_lines) * body_lh
        if total <= h - 18:
            chosen = (ft, fb, title_lines, body_lines, title_lh, body_lh, gap, total)
            break
    if chosen is None:
        scale = 60
        ts = max(17, round(title_size * scale / 100))
        bs = max(16, round(body_size * scale / 100))
        ft = font(ts, bold=True)
        fb = font(bs)
        title_lines = wrap(draw, title, ft, inner)
        body_lines = wrap(draw, body, fb, inner) if body else []
        title_lh = metrics(ft) + 4
        body_lh = metrics(fb) + 3
        gap = 8 if body_lines else 0
        total = len(title_lines) * title_lh + gap + len(body_lines) * body_lh
        chosen = (ft, fb, title_lines, body_lines, title_lh, body_lh, gap, total)
    ft, fb, title_lines, body_lines, title_lh, body_lh, gap, total = chosen
    cursor = y + max(10, (h - total) // 2)
    for line in title_lines:
        tw = draw.textlength(line, font=ft)
        draw.text((x + (w - tw) / 2, cursor), line, font=ft, fill=title_color)
        cursor += title_lh
    if body_lines:
        cursor += gap
        for line in body_lines:
            tw = draw.textlength(line, font=fb)
            draw.text((x + (w - tw) / 2, cursor), line, font=fb, fill=body_color)
            cursor += body_lh


def draw_panel(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    w: int,
    h: int,
    title: str,
    items: list[str],
    *,
    fill: str = SOFT,
    border: str = PRIMARY_DARK,
    title_color: str = PRIMARY_DARK,
) -> None:
    draw.rounded_rectangle((x, y, x + w, y + h), radius=28, fill=fill, outline=border, width=4)
    ft = font(38, bold=True)
    tw = draw.textlength(title, font=ft)
    draw.text((x + (w - tw) / 2, y + 28), title, font=ft, fill=title_color)
    draw.line((x + 40, y + 92, x + w - 40, y + 92), fill=border, width=2)
    fb = font(30)
    cursor = y + 125
    step = min(92, (h - 150) // max(1, len(items)))
    for item in items:
        r = 9
        cy = cursor + 20
        draw.ellipse((x + 46, cy - r, x + 46 + 2 * r, cy + r), fill=border)
        lines = wrap(draw, item, fb, w - 150)
        for idx, line in enumerate(lines):
            draw.text((x + 84, cursor + idx * 36), line, font=fb, fill=INK)
        cursor += step


def arrow(
    draw: ImageDraw.ImageDraw,
    points: list[tuple[int, int]],
    *,
    color: str = PRIMARY_DARK,
    width: int = 5,
    label: str | None = None,
    label_at: tuple[int, int] | None = None,
    dashed: bool = False,
) -> None:
    if len(points) < 2:
        return
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        if dashed:
            _dashed_segment(draw, x1, y1, x2, y2, color, width)
        else:
            draw.line((x1, y1, x2, y2), fill=color, width=width)
    (x1, y1), (x2, y2) = points[-2], points[-1]
    _arrow_head(draw, x1, y1, x2, y2, color, size=19)
    if label:
        if label_at is None:
            label_at = ((x1 + x2) // 2, (y1 + y2) // 2)
        _label(draw, label_at[0], label_at[1], label, color)


def _dashed_segment(draw, x1, y1, x2, y2, color, width, dash=16, gap=12):
    dx, dy = x2 - x1, y2 - y1
    length = (dx * dx + dy * dy) ** 0.5
    if length == 0:
        return
    ux, uy = dx / length, dy / length
    pos = 0.0
    while pos < length:
        end = min(pos + dash, length)
        draw.line(
            (x1 + ux * pos, y1 + uy * pos, x1 + ux * end, y1 + uy * end),
            fill=color,
            width=width,
        )
        pos += dash + gap


def _arrow_head(draw, x1, y1, x2, y2, color, size=18):
    import math

    angle = math.atan2(y2 - y1, x2 - x1)
    left = (
        x2 - size * math.cos(angle - math.pi / 7),
        y2 - size * math.sin(angle - math.pi / 7),
    )
    right = (
        x2 - size * math.cos(angle + math.pi / 7),
        y2 - size * math.sin(angle + math.pi / 7),
    )
    draw.polygon([(x2, y2), left, right], fill=color)


def _label(draw, cx, cy, text, color=INK):
    f = font(24, bold=True)
    tw = draw.textlength(text, font=f)
    pad_x, pad_y = 10, 4
    box = (cx - tw / 2 - pad_x, cy - 18 - pad_y, cx + tw / 2 + pad_x, cy + 18 + pad_y)
    draw.rounded_rectangle(box, radius=8, fill=PAPER, outline=None)
    draw.text((cx - tw / 2, cy - 18), text, font=f, fill=color)


def canvas(width: int, height: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (width, height), PAPER)
    return img, ImageDraw.Draw(img)


def save(img: Image.Image, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    img.save(path, "PNG", optimize=True)
    print("saved", path.relative_to(ROOT))


# ---------------------------------------------------------------------------
def structural() -> None:
    img, d = canvas(1840, 1000)
    draw_box(
        d, 40, 380, 310, 250, "Браузер", "ПК или смартфон\nHTML / CSS / JS\nкамера getUserMedia",
        fill="#F7F9FF", accent=PRIMARY_DARK,
    )
    draw_box(
        d, 440, 190, 290, 165, "HTTP :8080", "Waitress WSGI\n(основной сервер)",
        fill=SOFT, border=PRIMARY_DARK, title_color=PRIMARY_DARK,
    )
    draw_box(
        d, 440, 610, 290, 190, "HTTPS :8443", "Werkzeug + TLS\nсамоподписанный\nсертификат",
        fill=GREEN_SOFT, border=GREEN, title_color=GREEN,
    )
    draw_box(
        d, 810, 330, 350, 330, "Flask-приложение",
        "blueprints:\nauth, devices, dashboard,\napi, exports, admin,\ntraining\n\nCSRF, сессии, роли,\nзаголовки безопасности",
        fill="#FFFFFF", border=PRIMARY_DARK, accent=PRIMARY_DARK, title_size=32, body_size=24,
    )
    right = [
        (20, 115, "SQLite meter.db", "WAL, внешние ключи,\nкаскадное удаление", "#F7F9FF"),
        (160, 135, "Распознавание", "RapidOCR/ONNX + OpenCV\nTesseract, MLP-классификатор", SOFT),
        (320, 110, "Аномалии", "пороги, пересчёт по истории,\nуведомления в интерфейсе", AMBER_SOFT),
        (455, 105, "Экспорт и отчёты", "CSV, Excel, сводный отчёт", GREEN_SOFT),
        (585, 105, "Почта (smtplib)", "уведомления об аномалиях\nв фоновом потоке", GREEN_SOFT),
        (715, 115, "Разметка и обучение", "samples/, labels.json,\ndigit_mlp.npz", "#F7F9FF"),
        (870, 90, "Внешний SMTP-сервер", "STARTTLS / SSL", "#F3F4F8"),
    ]
    centers = []
    for y, h, title, body, fill in right:
        border = MUTED if title.startswith("Внешний") else LINE
        draw_box(d, 1320, y, 460, h, title, body, fill=fill, border=border,
                 title_color=INK, title_size=29, body_size=23)
        centers.append(y + h // 2)
    # Browser -> listeners
    arrow(d, [(350, 430), (440, 285)], label="HTTP", label_at=(392, 338))
    arrow(d, [(350, 580), (440, 700)], label="HTTPS", label_at=(392, 662))
    # Listeners -> Flask
    arrow(d, [(730, 285), (810, 420)])
    arrow(d, [(730, 700), (810, 570)])
    # Flask -> right components via a bus
    bus_x = 1245
    d.line((1160, 495, bus_x, 495), fill=PRIMARY_DARK, width=5)
    d.line((bus_x, centers[0], bus_x, centers[-2]), fill=PRIMARY_DARK, width=5)
    for cy in centers[:-1]:
        arrow(d, [(bus_x, cy), (1320, cy)])
    # Mail -> SMTP around the other components
    arrow(d, [(1780, 637), (1815, 637), (1815, 915), (1780, 915)], color=GREEN)
    # opencode
    draw_box(
        d, 40, 745, 310, 170, "opencode CLI", "ИИ-агент при установке:\nпроверка модулей\nи запуск тестов",
        fill="#F7F9FF", border=MUTED, title_color=INK,
    )
    arrow(d, [(350, 830), (760, 830), (760, 500), (810, 500)], color=MUTED, dashed=True,
          label="код", label_at=(555, 830))
    save(img, "03_structural.png")


def functional() -> None:
    img, d = canvas(1840, 1000)
    draw_panel(
        d, 40, 60, 540, 880, "Пользователь-обходчик",
        [
            "Регистрация и вход в систему",
            "Справочник своих приборов (CRUD)",
            "Загрузка фото или съёмка камерой",
            "Автоматическое распознавание показаний",
            "Ручная корректировка с сохранением исходного",
            "История и график потребления",
            "Экспорт истории в CSV и Excel",
            "Уведомления в интерфейсе и на e-mail",
        ],
        fill=SOFT, border=PRIMARY_DARK,
    )
    draw_panel(
        d, 1260, 100, 540, 800, "Администратор",
        [
            "Вход в систему",
            "Пользователи: роли, блокировка, сброс пароля",
            "Просмотр и ведение всех приборов",
            "Пороги выявления аномалий",
            "Настройка SMTP и тестовое письмо",
            "Сводный отчёт и экспорт CSV",
            "Разметка фото и обучение классификатора",
            "Журнал уведомлений об аномалиях",
        ],
        fill=GREEN_SOFT, border=GREEN, title_color=GREEN,
    )
    draw_box(
        d, 710, 270, 400, 360, "Веб-приложение",
        "Flask + SQLite\n\nраспознавание,\nаномалии, экспорт,\nпочта, отчёты,\nроли и доступ",
        fill=PAPER, border=PRIMARY_DARK, accent=PRIMARY_DARK, title_size=34, body_size=27,
    )
    arrow(d, [(580, 500), (710, 500)], color=PRIMARY_DARK)
    arrow(d, [(1260, 500), (1110, 500)], color=GREEN)
    draw_box(
        d, 640, 730, 540, 140, "Разграничение доступа",
        "пользователь — только свои приборы;\nадминистратор — все приборы и настройки",
        fill=AMBER_SOFT, border=AMBER, title_color=AMBER, title_size=28, body_size=24,
    )
    arrow(d, [(910, 630), (910, 730)], color=AMBER)
    save(img, "03_functional.png")


def recognition() -> None:
    img, d = canvas(1840, 1640)
    cx, cw = 610, 610
    rx, rw = 1320, 430
    lx, lw = 40, 430
    mid = cx + cw // 2
    rows = {
        "start": (20, 90),
        "upload": (135, 95),
        "valid": (255, 90),
        "rapid": (375, 135),
        "accepted": (535, 90),
        "mlp": (650, 95),
        "mlp_ok": (770, 90),
        "tess": (885, 125),
        "tess_ok": (1035, 90),
        "contours": (1150, 110),
        "contours_ok": (1285, 90),
        "result": (1450, 110),
    }
    draw_box(d, cx, rows["start"][0], cw, rows["start"][1], "Начало: выбрано устройство",
             "разрядность digits и число циферблатов dials",
             fill=SOFT, border=PRIMARY_DARK, title_size=29, body_size=22)
    draw_box(d, cx, rows["upload"][0], cw, rows["upload"][1], "Загрузка фотографии",
             "JPG / PNG / WEBP, не более 25 МБ; имя файла случайное",
             title_size=29, body_size=22)
    draw_box(d, cx, rows["valid"][0], cw, rows["valid"][1], "Файл корректен и читается?", "",
             fill=AMBER_SOFT, border=AMBER, title_color=AMBER, title_size=29)
    draw_box(d, cx, rows["rapid"][0], cw, rows["rapid"][1], "RapidOCR / ONNX",
             "grayscale, масштаб ×1 (×2 при необходимости)\nвыбор токена: score × (высота)^0.5 × длина,\nприоритет точной длины",
             fill=SOFT, border=PRIMARY_DARK, title_size=29, body_size=21)
    draw_box(d, cx, rows["accepted"][0], cw, rows["accepted"][1], "Токен принят? (score ≥ 0.4 / 0.5)", "",
             fill=AMBER_SOFT, border=AMBER, title_color=AMBER, title_size=28)
    draw_box(d, cx, rows["mlp"][0], cw, rows["mlp"][1], "Классификатор цифр MLP (rescue)",
             "только если RapidOCR не дал пригодного токена",
             title_size=28, body_size=21)
    draw_box(d, cx, rows["mlp_ok"][0], cw, rows["mlp_ok"][1], "Классификатор принят?", "",
             fill=AMBER_SOFT, border=AMBER, title_color=AMBER, title_size=29)
    draw_box(d, cx, rows["tess"][0], cw, rows["tess"][1], "Tesseract OCR",
             "окна циферблатов (×4, psm 6/7/11) и всё изображение\nголосование большинством, проверка длины и уверенности",
             title_size=29, body_size=21)
    draw_box(d, cx, rows["tess_ok"][0], cw, rows["tess_ok"][1], "Кандидаты прошли проверку?", "",
             fill=AMBER_SOFT, border=AMBER, title_color=AMBER, title_size=29)
    draw_box(d, cx, rows["contours"][0], cw, rows["contours"][1], "Контурные шаблоны цифр",
             "OpenCV: контуры, группировка в строки, сравнение с эталоном",
             title_size=28, body_size=21)
    draw_box(d, cx, rows["contours_ok"][0], cw, rows["contours_ok"][1], "Распознано?", "",
             fill=AMBER_SOFT, border=AMBER, title_color=AMBER, title_size=29)
    # right result boxes
    for key, title in (
        ("accepted", "Результат RapidOCR"),
        ("mlp_ok", "Результат MLP"),
        ("tess_ok", "Результат Tesseract"),
        ("contours_ok", "Результат контуров"),
    ):
        y, h = rows[key]
        draw_box(d, rx, y, rw, h, title, "value, confidence, pattern",
                 fill=GREEN_SOFT, border=GREEN, title_color=GREEN, title_size=27, body_size=21)
    # left error boxes
    draw_box(d, lx, rows["valid"][0], lw, rows["valid"][1], "Ошибка загрузки",
             "неверный формат / файл не читается",
             fill=RED_SOFT, border=RED, title_color=RED, title_size=26, body_size=21)
    draw_box(d, lx, rows["contours_ok"][0], lw, 100, "Не удалось распознать",
             "показано сообщение; ручной ввод значения",
             fill=RED_SOFT, border=RED, title_color=RED, title_size=26, body_size=21)
    # vertical arrows main
    order = ["start", "upload", "valid", "rapid", "accepted", "mlp", "mlp_ok",
             "tess", "tess_ok", "contours", "contours_ok", "result"]
    for first, second in zip(order, order[1:]):
        y1 = rows[first][0] + rows[first][1]
        y2 = rows[second][0]
        arrow(d, [(mid, y1), (mid, y2)])
    # decision branches
    mid_valid = rows["valid"][0] + rows["valid"][1] // 2
    arrow(d, [(cx, mid_valid), (lx + lw, mid_valid)], label="нет", label_at=(540, mid_valid - 16), color=RED)
    for key in ("accepted", "mlp_ok", "tess_ok", "contours_ok"):
        y, h = rows[key]
        cy = y + h // 2
        arrow(d, [(cx + cw, cy), (rx, cy)], label="да", label_at=(1270, cy - 16), color=GREEN)
    mid_contours = rows["contours_ok"][0] + rows["contours_ok"][1] // 2
    arrow(d, [(cx, mid_contours), (lx + lw, mid_contours)], label="нет", label_at=(540, mid_contours - 16), color=RED)
    # Tesseract fail -> contours
    y_tess_mid = rows["tess_ok"][0] + 45
    y_cont_mid = rows["contours"][0] + 45
    arrow(d, [(cx, y_tess_mid), (cx - 70, y_tess_mid), (cx - 70, y_cont_mid), (cx, y_cont_mid)],
          label="нет", label_at=(540, (y_tess_mid + y_cont_mid) // 2), color=AMBER)
    # merge bus on the right -> final box
    bus_x = 1800
    bus_points = []
    for key in ("accepted", "mlp_ok", "tess_ok", "contours_ok"):
        y, h = rows[key]
        bus_points.append(y + h // 2)
    for y in bus_points:
        d.line((rx + rw, y, bus_x, y), fill=PRIMARY_DARK, width=5)
    final_y = rows["result"][0]
    final_mid = final_y + rows["result"][1] // 2
    d.line((bus_x, bus_points[0], bus_x, final_mid), fill=PRIMARY_DARK, width=5)
    draw_box(
        d, cx, final_y, cw, rows["result"][1], "Показать значение пользователю",
        "ручная корректировка → сохранение показания",
        fill=PRIMARY, border=PRIMARY_DARK, title_color=PAPER, body_color="#E8ECFF",
        title_size=30, body_size=23,
    )
    arrow(d, [(bus_x, final_mid), (cx + cw, final_mid)], color=PRIMARY_DARK)
    save(img, "04_recognition.png")


def saving() -> None:
    img, d = canvas(1840, 1430)
    cx, cw = 590, 660
    rx, rw = 1340, 450
    lx, lw = 40, 430
    mid = cx + cw // 2
    draw_box(d, cx, 20, cw, 80, "Значение подтверждено или исправлено", "",
             fill=SOFT, border=PRIMARY_DARK, title_size=29)
    draw_box(d, cx, 130, cw, 115, "Сохранение в readings",
             "value, original_value (при правке),\nmanually_edited, image_path, note",
             title_size=29, body_size=23)
    draw_box(d, cx, 275, cw, 120, "Пересчёт аномалий по прибору",
             "история ORDER BY reading_at, id;\nстарые anomalies и notifications удаляются и создаются заново",
             fill=SOFT, border=PRIMARY_DARK, title_size=29, body_size=21)
    draw_box(d, cx, 425, cw, 110, "detect_anomalies(previous, current, settings)",
             "разность, рост, уменьшение,\nкороткий / длинный интервал, порядок дат",
             title_size=27, body_size=22)
    draw_box(d, cx, 565, cw, 85, "Найдены аномалии?", "",
             fill=AMBER_SOFT, border=AMBER, title_color=AMBER, title_size=29)
    draw_box(d, cx, 680, cw, 115, "Слияние в одну запись на показание",
             "kind или combined, максимальная важность,\nсообщения через «;»",
             title_size=28, body_size=22)
    draw_box(d, cx, 825, cw, 105, "Запись anomalies + notifications",
             "уведомление в интерфейсе\nс заголовком «Обнаружена аномалия»",
             title_size=27, body_size=21)
    draw_box(d, cx, 960, cw, 85, "Аномалия новая или изменилась?", "",
             fill=AMBER_SOFT, border=AMBER, title_color=AMBER, title_size=28)
    draw_box(d, cx, 1075, cw, 100, "Накоплены new_events → почта",
             "только при сохранении/правке показания, не при смене порогов",
             fill=GREEN_SOFT, border=GREEN, title_color=GREEN, title_size=27, body_size=21)
    draw_box(d, rx, 1075, rw, 100, "Почта SMTP",
             "владелец (email) + alert_recipients;\nфоновая отправка, таймаут 10 с",
             fill=GREEN_SOFT, border=GREEN, title_color=GREEN, title_size=27, body_size=21)
    draw_box(d, cx, 1260, cw, 100, "Обновление истории, графика и уведомлений", "конец",
             fill=PRIMARY, border=PRIMARY_DARK, title_color=PAPER, body_color="#E8ECFF",
             title_size=28, body_size=22)
    # main vertical arrows
    for y1, y2 in ((100, 130), (245, 275), (395, 425), (535, 565), (650, 680),
                   (795, 825), (930, 960), (1045, 1075), (1175, 1260)):
        arrow(d, [(mid, y1), (mid, y2)])
    # no anomalies -> update
    d.line((cx, 607, 525, 607), fill=AMBER, width=5)
    d.line((525, 607, 525, 1310), fill=AMBER, width=5)
    arrow(d, [(525, 1310), (cx, 1310)], color=AMBER)
    _label(d, 540, 592, "нет", AMBER)
    # not new/changed -> update (join the same left line)
    d.line((cx, 1002, 525, 1002), fill=AMBER, width=5)
    _label(d, 540, 987, "нет", AMBER)
    # email
    arrow(d, [(cx + cw, 1125), (rx, 1125)], label="да", label_at=(1295, 1109), color=GREEN)
    save(img, "04_saving.png")


def er_diagram() -> None:
    img, d = canvas(1840, 1320)

    def entity(x, y, w, h, name, fields, *, fill=PAPER, border=PRIMARY_DARK):
        draw_box(d, x, y, w, h, name, "\n".join(fields), fill=fill, border=border,
                 title_color=PRIMARY_DARK, title_size=30, body_size=22)

    entity(20, 40, 400, 320, "users", [
        "id INTEGER PK",
        "username TEXT UNIQUE",
        "password_hash TEXT",
        "email TEXT DEFAULT ''",
        "role TEXT ('user' / 'admin')",
        "is_blocked INTEGER",
        "created_at TEXT",
    ], fill=SOFT)
    entity(620, 40, 420, 230, "settings", [
        "key TEXT PK",
        "value TEXT",
        "",
        "пороги аномалий и параметры SMTP",
    ], fill="#F7F9FF", border=MUTED)
    entity(1260, 40, 420, 220, "login_attempts", [
        "identifier TEXT PK",
        "attempts INTEGER",
        "locked_until TEXT",
    ], fill="#F7F9FF", border=MUTED)
    entity(620, 430, 440, 330, "devices", [
        "id INTEGER PK",
        "owner_id FK → users.id",
        "kind ('water' / 'electricity')",
        "serial, location TEXT",
        "digits, dials INTEGER",
        "created_at TEXT",
    ])
    entity(620, 920, 440, 330, "readings", [
        "id INTEGER PK",
        "device_id FK → devices.id",
        "user_id FK → users.id",
        "reading_at, value, original_value",
        "manually_edited, image_path, note",
        "created_at TEXT",
    ], fill=GREEN_SOFT, border=GREEN)
    entity(20, 920, 400, 280, "anomalies", [
        "id INTEGER PK",
        "reading_id FK UNIQUE",
        "→ readings.id",
        "kind, severity, message",
        "created_at TEXT",
    ], fill=AMBER_SOFT, border=AMBER)
    entity(1200, 920, 420, 300, "notifications", [
        "id INTEGER PK",
        "reading_id FK → readings.id",
        "title, message TEXT",
        "is_read INTEGER",
        "created_at TEXT",
    ], fill=AMBER_SOFT, border=AMBER)

    # users -> devices (1:N)
    arrow(d, [(420, 300), (560, 300), (560, 470), (620, 470)])
    _label(d, 560, 390, "1 : N", PRIMARY_DARK)
    # users -> readings (1:N) below users and above the lower entities
    arrow(d, [(300, 360), (300, 860), (720, 860), (720, 920)])
    _label(d, 510, 860, "1 : N", PRIMARY_DARK)
    # devices -> readings (1:N)
    arrow(d, [(840, 760), (840, 920)])
    _label(d, 900, 840, "1 : N", PRIMARY_DARK)
    # readings -> anomalies (1:0..1)
    arrow(d, [(620, 1080), (420, 1080)], color=AMBER)
    _label(d, 520, 1064, "1 : 0..1", AMBER)
    # readings -> notifications (1:N)
    arrow(d, [(1060, 1080), (1200, 1080)], color=AMBER)
    _label(d, 1130, 1064, "1 : N", AMBER)
    save(img, "06_er.png")


def main() -> None:
    targets = sys.argv[1:] or ["structural", "functional", "recognition", "saving", "er"]
    mapping = {
        "structural": structural,
        "functional": functional,
        "recognition": recognition,
        "saving": saving,
        "er": er_diagram,
    }
    for name in targets:
        mapping[name]()


if __name__ == "__main__":
    main()
