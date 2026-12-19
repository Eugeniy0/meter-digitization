"""Inference for the small digit classifier (numpy only).

Weights are produced by scripts/train_digit_model.py and shipped in
app/models/digit_mlp.npz, so the target machine needs no ML framework.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

MODEL_PATH = Path(__file__).resolve().parent / "models" / "digit_mlp.npz"
W, H = 24, 40


@lru_cache(maxsize=1)
def _weights():
    data = np.load(MODEL_PATH)
    return data["w1"], data["b1"], data["w2"], data["b2"]


def available() -> bool:
    return MODEL_PATH.exists()


def to_features(image: np.ndarray) -> np.ndarray:
    """Grayscale cell -> normalized feature vector (same as training)."""
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(image.astype(np.float32), (W, H), interpolation=cv2.INTER_AREA)
    resized = (resized - resized.mean()) / (resized.std() + 1e-6)
    return resized.reshape(-1)


def classify(image: np.ndarray) -> tuple[int, float]:
    """Return (digit, probability)."""
    w1, b1, w2, b2 = _weights()
    x = to_features(image)
    hidden = np.maximum(0, x @ w1 + b1)
    logits = hidden @ w2 + b2
    logits -= logits.max()
    probs = np.exp(logits)
    probs /= probs.sum()
    index = int(np.argmax(probs))
    return index, float(probs[index])
