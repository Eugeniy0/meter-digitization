"""Train the small digit classifier shipped in app/models/digit_mlp.npz.

Runs on the developer machine only (needs Pillow + system fonts); the target
machine just loads the exported weights with numpy.

Usage:
    python scripts/train_digit_model.py [--fonts DIR] [--samples N]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "app" / "models"
W, H = 24, 40  # input size of the classifier

FONT_CANDIDATES = [
    "arial.ttf", "arialbd.ttf", "times.ttf", "timesbd.ttf", "calibri.ttf",
    "calibrib.ttf", "consola.ttf", "verdanab.ttf", "cour.ttf", "georgia.ttf",
    "tahoma.ttf", "segoeui.ttf", "impact.ttf", "comic.ttf", "trebuc.ttf",
]


def load_fonts(fonts_dir: Path) -> list[ImageFont.FreeTypeFont]:
    fonts = []
    for name in FONT_CANDIDATES:
        path = fonts_dir / name
        if path.exists():
            for size in (34, 44, 54):
                fonts.append(ImageFont.truetype(str(path), size))
    if not fonts:
        fonts = [ImageFont.load_default()]
    return fonts


def render_digit(digit: int, font: ImageFont.FreeTypeFont, rng: np.random.Generator) -> np.ndarray:
    canvas = Image.new("L", (60, 80), 255)
    draw = ImageDraw.Draw(canvas)
    text = str(digit)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = (60 - tw) / 2 - bbox[0] + rng.integers(-3, 4)
    y = (80 - th) / 2 - bbox[1] + rng.integers(-3, 4)
    draw.text((x, y), text, fill=0, font=font)
    image = np.asarray(canvas, dtype=np.float32)

    if rng.random() < 0.5:  # light digits on dark background
        image = 255.0 - image
    # random contrast / brightness
    image = image * rng.uniform(0.6, 1.2) + rng.uniform(-30, 30)
    # noise
    image += rng.normal(0, rng.uniform(2, 14), image.shape)
    # blur
    if rng.random() < 0.6:
        import cv2

        k = int(rng.choice([3, 5]))
        image = cv2.GaussianBlur(image, (k, k), 0)
    # small rotation / shear
    import cv2

    angle = float(rng.uniform(-7, 7))
    matrix = cv2.getRotationMatrix2D((30, 40), angle, 1.0)
    image = cv2.warpAffine(image, matrix, (60, 80), borderValue=float(image.mean()))
    # thicken or erode a bit
    if rng.random() < 0.4:
        image = cv2.erode(image, np.ones((2, 2), np.uint8))
    elif rng.random() < 0.4:
        image = cv2.dilate(image, np.ones((2, 2), np.uint8))
    return np.clip(image, 0, 255)


def to_features(image: np.ndarray) -> np.ndarray:
    import cv2

    resized = cv2.resize(image, (W, H), interpolation=cv2.INTER_AREA).astype(np.float32)
    resized = (resized - resized.mean()) / (resized.std() + 1e-6)
    return resized.reshape(-1)


def make_dataset(fonts, samples_per_digit: int, rng: np.random.Generator):
    xs, ys = [], []
    for digit in range(10):
        for _ in range(samples_per_digit):
            font = fonts[int(rng.integers(0, len(fonts)))]
            xs.append(to_features(render_digit(digit, font, rng)))
            ys.append(digit)
    return np.stack(xs), np.array(ys, dtype=np.int64)


def train(
    x: np.ndarray,
    y: np.ndarray,
    hidden: int = 64,
    epochs: int = 30,
    seed: int = 7,
    init: tuple | None = None,
    lr0: float = 3e-3,
):
    rng = np.random.default_rng(seed)
    n, d = x.shape
    onehot = np.eye(10)[y]
    if init is not None:
        w1, b1, w2, b2 = (np.array(p, dtype=np.float32) for p in init)
    else:
        w1 = rng.normal(0, np.sqrt(2 / d), (d, hidden)).astype(np.float32)
        b1 = np.zeros(hidden, dtype=np.float32)
        w2 = rng.normal(0, np.sqrt(2 / hidden), (hidden, 10)).astype(np.float32)
        b2 = np.zeros(10, dtype=np.float32)
    params = [w1, b1, w2, b2]
    moments = [np.zeros_like(p) for p in params]
    velocity = [np.zeros_like(p) for p in params]
    batch = 128
    step = 0
    for epoch in range(epochs):
        order = rng.permutation(n)
        total = 0.0
        for start in range(0, n, batch):
            idx = order[start:start + batch]
            xb, yb = x[idx], onehot[idx]
            h = np.maximum(0, xb @ w1 + b1)
            logits = h @ w2 + b2
            logits -= logits.max(axis=1, keepdims=True)
            probs = np.exp(logits)
            probs /= probs.sum(axis=1, keepdims=True)
            total += float(-np.log(probs[np.arange(len(idx)), y[idx]] + 1e-9).mean())
            dlogits = (probs - yb) / len(idx)
            dw2 = h.T @ dlogits
            db2 = dlogits.sum(axis=0)
            dh = dlogits @ w2.T
            dh[h <= 0] = 0
            dw1 = xb.T @ dh
            db1 = dh.sum(axis=0)
            grads = [dw1, db1, dw2, db2]
            step += 1
            lr = lr0 * (0.995 ** epoch)
            for i, (p, g) in enumerate(zip(params, grads)):
                moments[i] = 0.9 * moments[i] + 0.1 * g
                velocity[i] = 0.999 * velocity[i] + 0.001 * g * g
                mh = moments[i] / (1 - 0.9 ** step)
                vh = velocity[i] / (1 - 0.999 ** step)
                p -= lr * mh / (np.sqrt(vh) + 1e-8)
        if epoch % 5 == 0 or epoch == epochs - 1:
            print(f"epoch {epoch:02d} loss {total / (n / batch):.4f}")
    return w1, b1, w2, b2


def harvest_real_cells(labels_path: Path, samples_dir: Path, weights=None):
    """Cut digit cells out of labelled photos and label them from the caption.

    Alignment uses the OCR token that matches the expected value (or, when a
    trained model is available, a token with high per-cell agreement), so that
    the positional labels are trustworthy.
    """
    import json
    import sys

    sys.path.insert(0, str(ROOT))
    from app.recognition import _rapid_variants, load_image

    if not labels_path.exists():
        return [], []
    labels = json.loads(labels_path.read_text(encoding="utf-8"))
    cells, targets = [], []
    for name, meta in sorted(labels.items()):
        path = samples_dir / name
        value = meta.get("value")
        digits_count = int(meta.get("digits", 0))
        if not path.exists() or value is None or digits_count < 3:
            continue
        if abs(float(value) - int(float(value))) > 1e-9:
            continue  # decimal labels are ambiguous for positional cells
        expected = f"{int(float(value)):0{digits_count}d}"
        try:
            image = load_image(path)
        except ValueError:
            continue
        gray = image if image.ndim == 2 else None
        if gray is None:
            import cv2

            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        for text, score, bbox in _rapid_variants(image):
            if len(text) != len(expected):
                continue
            x, y, w, h = bbox
            if h < 8 or w / h < 2.5:
                continue
            cell_w = w / len(expected)
            crops = []
            for i in range(len(expected)):
                left = int(x + i * cell_w)
                right = int(x + (i + 1) * cell_w)
                ix = max(1, int((right - left) * 0.15))
                iy = max(1, int(h * 0.08))
                cell = gray[y + iy:y + h - iy, left + ix:right - ix]
                if cell.size == 0:
                    break
                crops.append(cell)
            if len(crops) != len(expected):
                continue
            if text != expected:
                if weights is None:
                    continue
                w1, b1, w2, b2 = weights
                agree = 0
                for cell, digit in zip(crops, expected):
                    feat = to_features(cell)
                    hidden = np.maximum(0, feat @ w1 + b1)
                    pred = int(np.argmax(hidden @ w2 + b2))
                    agree += int(pred == int(digit))
                if agree < 0.7 * len(expected):
                    continue
            for cell, digit in zip(crops, expected):
                cells.append(to_features(cell))
                targets.append(int(digit))
            break
    return cells, targets


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fonts", default=r"C:\Windows\Fonts")
    parser.add_argument("--samples", type=int, default=2500, help="samples per digit")
    args = parser.parse_args()

    rng = np.random.default_rng(42)
    fonts = load_fonts(Path(args.fonts))
    print(f"fonts: {len(fonts)}")
    x, y = make_dataset(fonts, args.samples, rng)
    order = rng.permutation(len(x))
    x, y = x[order], y[order]
    split = int(len(x) * 0.9)
    xt, yt, xv, yv = x[:split], y[:split], x[split:], y[split:]

    w1, b1, w2, b2 = train(xt, yt)

    def accuracy(xs, ys):
        h = np.maximum(0, xs @ w1 + b1)
        return float((np.argmax(h @ w2 + b2, axis=1) == ys).mean())

    print(f"train accuracy: {accuracy(xt, yt):.3f}")
    print(f"holdout accuracy: {accuracy(xv, yv):.3f}")

    # Fine-tune on real digit cells cut from labelled photos (samples/).
    samples_dir = ROOT / "samples"
    real_x, real_y = harvest_real_cells(samples_dir / "labels.json", samples_dir, weights=(w1, b1, w2, b2))
    if len(real_x) >= 8:
        print(f"real labelled cells: {len(real_x)}")
        real_x = np.stack(real_x)
        real_y = np.array(real_y, dtype=np.int64)
        order = np.random.default_rng(1).permutation(len(real_x))
        hold_n = max(2, len(real_x) // 5)
        hold, fit = order[:hold_n], order[hold_n:]
        before = accuracy(real_x[hold], real_y[hold])
        repeat = max(1, int(600 / len(fit)))
        w1, b1, w2, b2 = train(
            np.tile(real_x[fit], (repeat, 1)), np.tile(real_y[fit], repeat),
            epochs=12, init=(w1, b1, w2, b2), lr0=3e-4,
        )
        after = accuracy(real_x[hold], real_y[hold])
        print(f"real cells holdout accuracy: {before:.3f} -> {after:.3f} ({hold_n} ячеек)")
        print(f"synthetic holdout after fine-tune: {accuracy(xv, yv):.3f}")
    else:
        print(f"real labelled cells: {len(real_x)} (мало для дообучения, нужно >= 8)")

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(MODEL_DIR / "digit_mlp.npz", w1=w1, b1=b1, w2=w2, b2=b2)
    (MODEL_DIR / "digit_mlp.json").write_text(
        json.dumps({"input": [W, H], "hidden": int(w1.shape[1]), "classes": 10}),
        encoding="utf-8",
    )
    print("saved", MODEL_DIR / "digit_mlp.npz")


if __name__ == "__main__":
    main()
