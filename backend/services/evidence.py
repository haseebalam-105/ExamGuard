"""Evidence screenshots: genuine captured frames, saved raw plus an annotated copy."""
import os
from datetime import datetime

import cv2

from .. import config

LABEL_COLOURS = {"low": (50, 160, 200), "medium": (50, 140, 230), "high": (77, 77, 196)}


def annotate(frame, result, label, severity, ts):
    img = frame.copy()
    h, w = img.shape[:2]
    colour = (90, 160, 60) if result["face_count"] <= 1 else (60, 60, 200)
    for (x, y, bw, bh) in result["faces"]:
        p1, p2 = (int(x * w), int(y * h)), (int((x + bw) * w), int((y + bh) * h))
        cv2.rectangle(img, p1, p2, colour, 2)
    for (x, y, bw, bh) in result.get("motion_boxes", []):
        cv2.rectangle(img, (int(x * w), int(y * h)), (int((x + bw) * w), int((y + bh) * h)), (200, 140, 40), 1)
    bar = int(h * 0.075) + 8
    cv2.rectangle(img, (0, h - bar), (w, h), (35, 43, 54), -1)
    cv2.putText(img, f"{label} | faces: {result['face_count']} | motion: {result['motion_pct']:.1f}%",
                (8, h - bar + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (240, 240, 240), 1, cv2.LINE_AA)
    cv2.putText(img, f"{ts}  - Suspicious activity, requires review",
                (8, h - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 210, 220), 1, cv2.LINE_AA)
    return img


def save_evidence(frame, result, session_id, event_type, label, severity):
    """Write raw + annotated JPEGs. Returns (raw_rel, annotated_rel, width, height) relative to EVIDENCE_DIR."""
    stamp = datetime.now()
    ts = stamp.strftime("%Y-%m-%d %H:%M:%S")
    folder = config.EVIDENCE_DIR / f"session_{session_id}"
    folder.mkdir(parents=True, exist_ok=True)
    base = f"{stamp.strftime('%Y%m%d_%H%M%S_%f')}_{event_type}"
    raw_rel = f"session_{session_id}/{base}.jpg"
    ann_rel = f"session_{session_id}/{base}_annotated.jpg"
    ok1 = cv2.imwrite(str(config.EVIDENCE_DIR / raw_rel), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
    ok2 = cv2.imwrite(str(config.EVIDENCE_DIR / ann_rel), annotate(frame, result, label, severity, ts), [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not (ok1 and ok2):
        raise IOError("Could not write evidence image")
    h, w = frame.shape[:2]
    return raw_rel, ann_rel, w, h


def evidence_path(rel):
    """Resolve a stored relative path safely inside the evidence directory."""
    p = (config.EVIDENCE_DIR / rel).resolve()
    if config.EVIDENCE_DIR.resolve() not in p.parents:
        return None
    return p if p.is_file() else None
