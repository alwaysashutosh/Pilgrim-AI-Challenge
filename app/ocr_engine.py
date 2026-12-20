"""Image panel segmentation and RapidOCR geometry extraction."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

from app.models import OCRLine, PanelName


@lru_cache(maxsize=1)
def _get_ocr() -> RapidOCR:
    return RapidOCR()


def _measure_ink_height(crop_bgr: np.ndarray) -> float:
    """Measure true rendered vertical ink span (pixels) inside an OCR crop."""
    if crop_bgr.size == 0:
        return 0.0
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    # Use Otsu binary inverse assuming dark text on light packaging; fallback if light-on-dark
    _, th = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # If foreground covers >65% of box, it's likely light text on dark background -> invert
    if float(np.count_nonzero(th)) / float(th.size) > 0.65:
        th = cv2.bitwise_not(th)
    row_counts = np.count_nonzero(th, axis=1)
    # Ignore tiny 1-pixel specks (<2 active pixels in row) if text is wider
    min_pixels = 2 if crop_bgr.shape[1] >= 12 else 1
    active_rows = np.where(row_counts >= min_pixels)[0]
    if len(active_rows) == 0:
        return float(crop_bgr.shape[0])
    return float(active_rows[-1] - active_rows[0] + 1)


def detect_panels(img_bgr: np.ndarray) -> list[tuple[PanelName, np.ndarray, int, int]]:
    """Split flat artwork image into FRONT and BACK panels (or SINGLE if undivided).

    Returns list of (panel_name, sub_image_bgr, x_offset, y_offset).
    """
    h, w = img_bgr.shape[:2]
    # Landscape dual-panel flat pack layout (e.g. Front on left, Back on right)
    if w >= h * 1.05:
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        # Search central band [42% .. 58%] for the column with lowest edge/text variance
        x_start = int(w * 0.42)
        x_end = int(w * 0.58)
        mid_strip = gray[int(h * 0.08) : int(h * 0.92), x_start:x_end]
        col_std = np.std(mid_strip, axis=0)
        split_rel = int(np.argmin(col_std))
        split_x = x_start + split_rel
        # Sanity check: ensure both sides are substantial
        if 0.35 * w <= split_x <= 0.65 * w:
            return [
                ("FRONT", img_bgr[:, :split_x], 0, 0),
                ("BACK", img_bgr[:, split_x:], split_x, 0),
            ]
    return [("SINGLE", img_bgr, 0, 0)]


def _parse_box_coords(box: Any) -> tuple[int, int, int, int]:
    xs = [float(p[0]) for p in box]
    ys = [float(p[1]) for p in box]
    return int(round(min(xs))), int(round(min(ys))), int(round(max(xs))), int(round(max(ys)))


def _recover_low_confidence_crop(
    ocr: RapidOCR, panel_img: np.ndarray, x1: int, y1: int, x2: int, y2: int
) -> list[tuple[tuple[int, int, int, int], str, float]] | None:
    """Upscale a low-confidence text region 3x and re-run OCR."""
    ph, pw = panel_img.shape[:2]
    pad_x, pad_y = 12, 8
    cx1, cy1 = max(0, x1 - pad_x), max(0, y1 - pad_y)
    cx2, cy2 = min(pw, x2 + pad_x), min(ph, y2 + pad_y)
    crop = panel_img[cy1:cy2, cx1:cx2]
    if crop.size == 0 or crop.shape[0] < 4 or crop.shape[1] < 4:
        return None
    up = cv2.resize(crop, (crop.shape[1] * 3, crop.shape[0] * 3), interpolation=cv2.INTER_CUBIC)
    res, _ = ocr(up)
    if not res:
        return None
    recovered: list[tuple[tuple[int, int, int, int], str, float]] = []
    for box, txt, score in res:
        bx1, by1, bx2, by2 = _parse_box_coords(box)
        mapped = (
            cx1 + int(round(bx1 / 3.0)),
            cy1 + int(round(by1 / 3.0)),
            cx1 + int(round(bx2 / 3.0)),
            cy1 + int(round(by2 / 3.0)),
        )
        recovered.append((mapped, txt.strip(), float(score)))
    return recovered


def extract_ocr_lines(image_path: str | Path) -> tuple[list[OCRLine], tuple[int, int]]:
    """Run panel-aware OCR with ink-height measurement and crop recovery.

    Returns (lines, (image_width, image_height)).
    """
    path = Path(image_path)
    img_bgr = cv2.imread(str(path))
    if img_bgr is None:
        raise ValueError(f"Could not decode image: {path}")

    img_h, img_w = img_bgr.shape[:2]
    ocr = _get_ocr()
    lines: list[OCRLine] = []

    for panel_name, panel_img, off_x, off_y in detect_panels(img_bgr):
        ph, pw = panel_img.shape[:2]
        res, _ = ocr(panel_img)
        if not res:
            continue

        for box, txt, score in res:
            raw_txt = txt.strip()
            conf = float(score)
            x1, y1, x2, y2 = _parse_box_coords(box)

            # Recover tiny/blurry lines that scored below threshold
            if conf < 0.85:
                recovered = _recover_low_confidence_crop(ocr, panel_img, x1, y1, x2, y2)
                if recovered and max(r[2] for r in recovered) > conf + 0.05:
                    for rbox, rtxt, rconf in recovered:
                        if not rtxt:
                            continue
                        rx1, ry1, rx2, ry2 = rbox
                        rx1, ry1 = max(0, rx1), max(0, ry1)
                        rx2, ry2 = min(pw, rx2), min(ph, ry2)
                        ink_h = _measure_ink_height(panel_img[ry1:ry2, rx1:rx2])
                        lines.append(
                            OCRLine(
                                text=rtxt,
                                confidence=rconf,
                                panel=panel_name,
                                bbox=(off_x + rx1, off_y + ry1, off_x + rx2, off_y + ry2),
                                box_height_px=float(max(1, ry2 - ry1)),
                                ink_height_px=ink_h,
                            )
                        )
                    continue

            if not raw_txt:
                continue
            cx1, cy1 = max(0, x1), max(0, y1)
            cx2, cy2 = min(pw, x2), min(ph, y2)
            ink_h = _measure_ink_height(panel_img[cy1:cy2, cx1:cx2])
            lines.append(
                OCRLine(
                    text=raw_txt,
                    confidence=conf,
                    panel=panel_name,
                    bbox=(off_x + cx1, off_y + cy1, off_x + cx2, off_y + cy2),
                    box_height_px=float(max(1, cy2 - cy1)),
                    ink_height_px=ink_h,
                )
            )

    # Sort top-to-bottom, left-to-right within each panel
    panel_order = {"FRONT": 0, "SINGLE": 0, "BACK": 1}
    lines.sort(key=lambda ln: (panel_order[ln.panel], ln.bbox[1], ln.bbox[0]))
    return lines, (img_w, img_h)
