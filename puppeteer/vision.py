"""Find a small picture inside a window capture. Everything runs at 1x, so Retina and normal screens agree."""
from __future__ import annotations

import base64

import cv2
import numpy as np

from .i18n import T


def decode(png: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(T("err.shot_read"))
    return img


def encode(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ValueError(T("err.image_write"))
    return buf.tobytes()


def fit(img: np.ndarray, w: float, h: float) -> np.ndarray:
    w, h = max(1, int(round(w))), max(1, int(round(h)))
    if img.shape[1] == w and img.shape[0] == h:
        return img
    shrink = w < img.shape[1]
    return cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA if shrink else cv2.INTER_LINEAR)


def crop_template(img: np.ndarray, x0: float, y0: float, x1: float, y1: float) -> str:
    """Cut a region given as fractions and return a base64 PNG. Pictures that are too small or too plain cannot be recognized."""
    H, W = img.shape[:2]
    a, b = sorted((x0, x1))
    c, d = sorted((y0, y1))
    part = img[int(max(0, c) * H):int(min(1, d) * H), int(max(0, a) * W):int(min(1, b) * W)]
    if part.shape[0] < 12 or part.shape[1] < 12:
        raise ValueError(T("err.box_small"))
    if float(part.std(axis=(0, 1)).max()) < 6:
        raise ValueError(T("err.box_flat"))
    return base64.b64encode(encode(part)).decode()


def find(img: np.ndarray, template_b64: str, ref_w: int, ref_h: int):
    """Return (similarity, center x, center y), with the center as fractions of the whole window."""
    tpl = decode(base64.b64decode(template_b64))
    img = fit(img, ref_w, ref_h)
    if tpl.shape[0] > img.shape[0] or tpl.shape[1] > img.shape[1]:
        return 0.0, 0.5, 0.5
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    res = np.nan_to_num(res, nan=0.0, posinf=0.0, neginf=0.0)
    _, score, _, (px, py) = cv2.minMaxLoc(res)
    return (float(score), (px + tpl.shape[1] / 2) / ref_w, (py + tpl.shape[0] / 2) / ref_h)


def change(a: np.ndarray, b: np.ndarray) -> float:
    """Share of the picture that differs between two captures, 0 to 1. Compared at a small size to ignore tiny animations."""
    size = (max(8, a.shape[1] // 4), max(8, a.shape[0] // 4))
    x, y = (cv2.GaussianBlur(cv2.resize(i, size, interpolation=cv2.INTER_AREA), (5, 5), 0) for i in (a, b))
    return float((cv2.absdiff(x, y).max(axis=2) > 28).mean())
