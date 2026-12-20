"""Local phone detector.

Uses a YOLOv8n ONNX model (COCO "cell phone" class) loaded from models/.
Frames are processed in memory and never written to disk or sent anywhere.
The detector is a practical heuristic, not proof of intent: a phone lying on
the desk can be detected, and a phone held low/partially visible can be missed.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import cv2
import numpy as np

BASE = Path(__file__).resolve().parent
MODEL_PATH = BASE / "models" / "yolov8n.onnx"
NAMES_PATH = BASE / "models" / "coco.names"

_net = None
_names: Optional[list[str]] = None


def load_model() -> tuple[bool, str]:
    """Load the ONNX model once. Returns (ok, detail)."""
    global _net, _names
    if _net is not None:
        return True, "ready"
    if not MODEL_PATH.exists() or not NAMES_PATH.exists():
        return False, "phone-model-missing"
    try:
        net = cv2.dnn.readNetFromONNX(str(MODEL_PATH))
        net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        _names = [line.strip() for line in NAMES_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
        _net = net
        return True, "ready"
    except Exception as exc:
        return False, f"phone-model-error:{type(exc).__name__}"


def detect_phones(frame, conf_threshold: float = 0.45, nms_threshold: float = 0.45) -> tuple[list[dict], str]:
    """Return phone detections in frame coordinates and a status string."""
    ok, detail = load_model()
    if not ok:
        return [], detail
    if frame is None or len(frame.shape) != 3:
        return [], "no-frame"

    h, w = frame.shape[:2]
    if w < 32 or h < 32:
        return [], "frame-too-small"

    blob = cv2.dnn.blobFromImage(frame, 1 / 255.0, (640, 640), swapRB=True, crop=False)
    _net.setInput(blob)
    output = _net.forward()

    # YOLOv8 export: (1, 84, 8400) or (1, 8400, 84). 84 = 4 box + 80 classes.
    if output.ndim == 3 and output.shape[0] == 1:
        output = output[0]
    if output.shape[0] == 84 and output.shape[1] == 8400:
        output = output.T
    elif output.shape[0] != 8400:
        return [], f"unexpected-output:{output.shape}"

    boxes: list[list[int]] = []
    confs: list[float] = []
    ids: list[int] = []
    for det in output:
        scores = det[4:]
        cid = int(scores.argmax())
        conf = float(scores[cid])
        if conf < conf_threshold:
            continue
        cx, cy, bw, bh = (float(v) for v in det[:4])
        # blobFromImage resized directly (no letterbox), so map by the same ratio.
        x = cx * w / 640.0
        y = cy * h / 640.0
        bw = bw * w / 640.0
        bh = bh * h / 640.0
        boxes.append([int(x - bw / 2), int(y - bh / 2), int(bw), int(bh)])
        confs.append(conf)
        ids.append(cid)

    if not boxes:
        return [], "ok"

    keep = cv2.dnn.NMSBoxes(boxes, confs, conf_threshold, nms_threshold)
    picks = np.array(keep).flatten().tolist() if len(keep) else []
    result: list[dict] = []
    for i in picks:
        x, y, bw, bh = boxes[i]
        result.append({
            "label": _names[ids[i]] if ids[i] < len(_names) else str(ids[i]),
            "confidence": round(confs[i], 3),
            "x": x, "y": y, "w": bw, "h": bh,
            "cx": x + bw / 2, "cy": y + bh / 2,
            "cy_norm": (y + bh / 2) / h,
            "h_norm": bh / h,
        })
    result.sort(key=lambda d: -d["confidence"])
    return result, "ok"