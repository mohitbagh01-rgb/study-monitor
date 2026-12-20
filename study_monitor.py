#!/usr/bin/env python3
"""
Study Monitor - local study accountability helper for Windows.

What it does:
  * checks the active window/app and OCRs its visible text every few minutes
    (configurable; the image is deleted immediately after OCR)
  * optionally checks the webcam for a phone and for a live picture (no video
    is saved); the phone detector is a local YOLOv8n ONNX model
  * estimates whether the active page/app looks like study material
  * speaks an English reminder when it thinks you are not studying
  * tracks study minutes toward a daily goal and writes a small CSV log
  * has a status card with Study / Break / Snooze / Settings controls

Privacy / safety:
  * no screenshots or video are saved by default; the OCR image is temporary
  * only a short text preview is kept in the state/log, not the full page
  * excluded apps (password managers/messengers) are not OCR'd
  * everything runs locally; no cloud service
  * this is a helper, not a mind reader. A phone detection is a signal, not
    proof; use the Study/Break/Snooze buttons for false positives, breaks,
    and legitimate quiet periods.

Usage:
  python study_monitor.py
  python study_monitor.py --once
  python study_monitor.py --console --interval 10 --max-checks 5 --no-sound
  python study_monitor.py --say "Bhai, padh le."
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Optional

import tkinter as tk
from tkinter import messagebox

try:
    import psutil
except Exception:
    psutil = None

try:
    import phone_detect
except Exception:
    phone_detect = None

try:
    import win32gui
    import win32process
except Exception:
    win32gui = None
    win32process = None


BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"
LOG_DIR = BASE / "logs"
STATE_PATH = BASE / "state.json"
LOG_PATH = LOG_DIR / "study_log.csv"

MUTEX_NAME = "Local\\StudyMonitorSingleton"
_mutex_handle = None


def load_config() -> dict:
    default = {
        "check_interval_sec": 300,  # OCR interval; kept for older settings
        "signal_interval_sec": 3,
        "ocr_interval_sec": 300,
        "log_interval_sec": 60,
        "max_credit_sec": 30,
        "grace_sec": 30,
        "grace_checks": 2,  # legacy, ignored
        "repeat_min": 15,
        "study_minutes": 25,
        "break_minutes": 10,
        "snooze_minutes": 10,
        "ocr_enabled": True,
        "ocr_preview_chars": 300,
        "ocr_timeout_sec": 15,
        "camera_enabled": False,
        "camera_index": 0,
        "phone_detection_enabled": True,
        "phone_confidence": 0.45,
        "phone_nms": 0.45,
        "phone_held_height": 0.18,
        "current_task": "",
        "log_window_title": False,
        "reminder_text": "You have not been studying for a while. Please pick up your work.",
        "code_processes": [
            "code.exe", "code - insiders.exe", "pycharm64.exe", "idea64.exe",
            "devenv.exe", "cursor.exe", "notepad++.exe",
        ],
        "document_processes": [
            "obsidian.exe", "notion.exe", "winword.exe", "excel.exe",
            "powerpnt.exe", "acrobat.exe", "acrobatreader.exe",
            "notepad.exe", "wordpad.exe",
        ],
        "ai_chat_processes": ["hermes.exe"],
        "study_processes": [
            "code.exe", "code - insiders.exe", "pycharm64.exe", "idea64.exe",
            "devenv.exe", "cursor.exe", "notepad++.exe",
        ],
        "nonstudy_processes": ["spotify.exe", "netflix.exe", "steam.exe", "facebook.exe", "instagram.exe"],
        "excluded_processes": [
            "bitwarden.exe", "1password.exe", "keepass.exe", "dashlane.exe",
            "lastpass.exe", "discord.exe", "telegram.exe", "whatsapp.exe",
        ],
        "browser_processes": ["chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe"],
        "study_title_keywords": [
            "notes", "notebook", "pdf", "docs.google", "lecture", "tutorial",
            "python", "java", "javascript", "html", "css", "sql", "docker",
            "linux", "math", "physics", "chemistry", "biology", "chapter",
            "assignment", "project", "study", "books", "reading", "leetcode",
            "hackerrank", "stackoverflow", "github", "resume", "portfolio",
            "chatgpt", "openai", "explained", "course", "class", "practice",
            "homework", "problem", "solution", "documentation", "docs",
            "khan academy", "coursera", "edx", "udemy", "wikipedia", "medium",
            "article", "revision", "exam", "college", "university", "bca",
            "code", "coding", "programming", "debug", "function", "loop",
            "variable", "database", "machine learning", "genai", "llm", "prompt",
        ],
        "nonstudy_title_keywords": [
            "instagram", "facebook", "twitter", "whatsapp", "netflix",
            "prime video", "spotify", "music", "song", "movie", "game",
            "gaming", "shopping", "cricket", "bollywood", "trending", "reels",
            "short", "dating", "chat", "messages", "funny", "vlog",
        ],
    }
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            default.update(data)
        except Exception as exc:
            print(f"Config read failed, using defaults: {exc}")
    return default


def now_iso() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat(timespec="seconds")


def today() -> str:
    return dt.date.today().isoformat()


def load_state(cfg: dict) -> dict:
    state = {
        "date": today(),
        "study_seconds": 0,
        "last_check": 0,
        "last_status": None,
        "last_reason": "",
        "last_confidence": 0.0,
        "paused_until": 0,
        "manual_study_until": 0,
        "snooze_until": 0,
        "last_reminder": 0,
        "nonstudy_streak": 0,
        "goal_reached": False,
        "window_title": "",
        "process": "",
        "camera_status": "",
        "camera_reason": "",
        "camera_live": False,
        "phone_state": "",
        "phone_detail": "",
        "phone_confidence": 0.0,
        "phone_count": 0,
        "ocr_status": "",
        "ocr_preview": "",
        "ocr_text": "",
        "ocr_reason": "",
        "last_ocr_check": 0,
        "nonstudy_since": 0,
    }
    if STATE_PATH.exists():
        try:
            saved = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                state.update(saved)
        except Exception:
            pass
    if state.get("date") != today():
        state.update({
            "date": today(),
            "study_seconds": 0,
            "last_check": 0,
            "last_status": None,
            "last_reason": "",
            "last_confidence": 0.0,
            "paused_until": 0,
            "manual_study_until": 0,
            "snooze_until": 0,
            "last_reminder": 0,
            "nonstudy_streak": 0,
            "goal_reached": False,
            "ocr_status": "",
            "ocr_preview": "",
            "ocr_text": "",
            "ocr_reason": "",
            "last_ocr_check": 0,
            "camera_live": False,
            "phone_state": "",
            "phone_detail": "",
            "phone_confidence": 0.0,
            "phone_count": 0,
            "nonstudy_since": 0,
        })
    return state


def save_state(state: dict) -> None:
    try:
        STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"state save failed: {exc}")


def acquire_singleton() -> bool:
    """Return False if another Study Monitor instance already holds the mutex."""
    global _mutex_handle
    if os.name != "nt":
        return True
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return True
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return False
    _mutex_handle = handle
    return True


def active_window() -> dict:
    if win32gui is None or win32process is None:
        return {"title": "", "process": "", "pid": 0}
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return {"title": "", "process": "", "pid": 0}
        title = win32gui.GetWindowText(hwnd) or ""
        tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        process = ""
        if psutil is not None and pid:
            try:
                process = psutil.Process(pid).name().lower()
            except Exception:
                process = ""
        return {"title": title, "process": process, "pid": pid}
    except Exception:
        return {"title": "", "process": "", "pid": 0}


def open_camera(index: int):
    """Open a camera with a Windows-friendly backend order. Returns (cap, detail)."""
    try:
        import cv2
    except Exception:
        return None, "opencv-missing"

    last_detail = "no-camera"
    backends = (
        ("DSHOW", getattr(cv2, "CAP_DSHOW", -1)),
        ("MSMF", getattr(cv2, "CAP_MSMF", -1)),
        ("ANY", getattr(cv2, "CAP_ANY", -1)),
    )
    for backend_name, backend_id in backends:
        try:
            cap = cv2.VideoCapture(int(index), backend_id)
            if cap.isOpened():
                return cap, backend_name
            cap.release()
        except Exception as exc:
            last_detail = f"error:{type(exc).__name__}"
    return None, last_detail


def camera_check(cfg: dict) -> tuple[Optional[bool], str]:
    if not cfg.get("camera_enabled"):
        return None, "camera-off"
    try:
        import cv2
    except Exception:
        return None, "opencv-missing"

    cap, backend = open_camera(int(cfg.get("camera_index", 0)))
    if cap is None:
        return None, backend or "no-camera"

    try:
        ok, frame = cap.read()
        if not ok or frame is None:
            return None, "camera-failed"
        mean = float(frame.mean())
        std = float(frame.std())
        if mean < 8:
            return False, "black-or-empty"
        if std < 5:
            return None, "low-detail"
        return True, f"camera-active ({backend})"
    except Exception as exc:
        return None, f"camera-error:{type(exc).__name__}"
    finally:
        try:
            cap.release()
        except Exception:
            pass


def camera_phone_check(cfg: dict) -> dict:
    """One camera read: liveness + optional phone detection.

    Returns a dict with:
      state: "use" | "present" | "none" | "unavailable"
      detail: human-readable reason
      live: whether the camera produced a usable frame
      confidence / phone / phone_count: detection details
    Two frames are read so a single flicker does not become a phone event.
    """
    result = {"state": "unavailable", "detail": "camera-off", "live": False,
              "confidence": 0.0, "phone": None, "phone_count": 0}
    if not cfg.get("camera_enabled"):
        return result
    if phone_detect is None:
        result["detail"] = "phone-module-missing"
        return result
    if not cfg.get("phone_detection_enabled", True):
        result["detail"] = "phone-detection-off"
        return result
    ok, detail = phone_detect.load_model()
    if not ok:
        result["detail"] = detail
        return result

    cap, backend = open_camera(int(cfg.get("camera_index", 0)))
    if cap is None:
        result["detail"] = backend or "no-camera"
        return result

    try:
        frames = []
        for index in range(2):
            ok_frame, frame = cap.read()
            if not ok_frame or frame is None:
                result["detail"] = "camera-failed"
                return result
            frames.append(frame)
            if index == 0:
                time.sleep(0.15)

        mean = float(frames[0].mean())
        std = float(frames[0].std())
        if mean < 8:
            result["detail"] = "black-or-empty"
            return result
        if std < 5:
            result["detail"] = "low-detail"
            return result
        result["live"] = True

        conf_threshold = float(cfg.get("phone_confidence", 0.45))
        nms_threshold = float(cfg.get("phone_nms", 0.45))
        per_frame: list[list[dict]] = []
        for frame in frames:
            detections, reason = phone_detect.detect_phones(
                frame, conf_threshold, nms_threshold
            )
            if reason != "ok":
                result["detail"] = f"detector:{reason}"
                result["live"] = False
                return result
            per_frame.append([d for d in detections if d["label"] == "cell phone"])

        if not per_frame[0] and not per_frame[1]:
            result["state"] = "none"
            result["detail"] = "no-phone"
            return result

        # Confirm only when both frames see a phone. One frame = possible flicker.
        if per_frame[0] and per_frame[1]:
            best = max(per_frame[0] + per_frame[1], key=lambda d: d["confidence"])
            # Held vs desk is a geometry question. Confidence alone is not:
            # a phone lying on a desk can be detected with high confidence.
            held = best["h_norm"] >= float(cfg.get("phone_held_height", 0.18))
            result["state"] = "use" if held else "present"
            result["detail"] = (
                ("phone-use " if held else "phone-on-desk ")
                + f"({best['confidence']:.2f}, y={best['cy_norm']:.2f}, h={best['h_norm']:.2f})"
            )
            result["confidence"] = best["confidence"]
            result["phone"] = best
            result["phone_count"] = len(per_frame[0]) + len(per_frame[1])
            return result

        best = max(per_frame[0] + per_frame[1], key=lambda d: d["confidence"])
        result["state"] = "present"
        result["detail"] = f"phone-flicker ({best['confidence']:.2f})"
        result["confidence"] = best["confidence"]
        result["phone"] = best
        result["phone_count"] = 1
        return result
    finally:
        try:
            cap.release()
        except Exception:
            pass


def probe_cameras() -> list[dict]:
    """Return a diagnostic snapshot for camera indices 0-3. No frames are saved."""
    try:
        import cv2
    except Exception:
        return [{"index": 0, "status": "opencv-missing"}]

    results: list[dict] = []
    for index in range(0, 4):
        cap, backend = open_camera(index)
        if cap is None:
            results.append({"index": index, "status": "unavailable", "detail": backend or "no-camera"})
            continue
        try:
            ok, frame = cap.read()
            if ok and frame is not None:
                results.append({
                    "index": index,
                    "status": "ok",
                    "backend": backend,
                    "mean": round(float(frame.mean()), 1),
                    "width": int(frame.shape[1]),
                    "height": int(frame.shape[0]),
                })
            else:
                results.append({"index": index, "status": "no-frame", "backend": backend})
        finally:
            try:
                cap.release()
            except Exception:
                pass
        time.sleep(0.2)
    return results


def clean_ocr_text(text: str, limit: int) -> str:
    """Collapse whitespace and keep only a short local preview."""
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:max(0, int(limit))]


def strip_monitor_overlay(text: str) -> str:
    """Remove the monitor's own labels if they were caught in the capture."""
    text = re.sub(r"Study Monitor", " ", text, flags=re.I)
    text = re.sub(r"Study\s*/\s*Break\s*/\s*Snooze", " ", text, flags=re.I)
    text = re.sub(
        r"If the reading is wrong.*?Settings changes the interval and goal\.",
        " ", text, flags=re.I | re.S,
    )
    for marker in (
        "Today:", "Remaining:", "Next check:", "Last:", "Camera:", "Page:",
        "Study 25m", "Break 10m", "Snooze 10m", "Settings", "Test sound",
        "Open log", "Stop", "Snooze",
    ):
        text = re.sub(re.escape(marker), " ", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def ocr_image_file(image_path: str, cfg: dict) -> tuple[Optional[str], str]:
    script = BASE / "ocr_engine.ps1"
    if not script.exists():
        return None, "ocr-script-missing"
    timeout = max(5, int(cfg.get("ocr_timeout_sec", 15)))
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(script), image_path],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None, "ocr-timeout"
    except Exception as exc:
        return None, f"ocr-error:{type(exc).__name__}"

    text = (proc.stdout or "").strip()
    if proc.returncode != 0:
        lines = [line for line in (proc.stderr or "").splitlines() if line.strip()]
        detail = lines[-1][:200] if lines else str(proc.returncode)
        return None, "ocr-exit:" + detail
    if not text:
        return None, "ocr-empty"
    if text == "NO_OCR_ENGINE":
        return None, "ocr-no-engine"
    return text, "ok"


def capture_window_image(hwnd: int):
    """Render the foreground window itself, avoiding windows on top of it."""
    if win32gui is None:
        return None
    hdc = None
    memdc = None
    bmp = None
    try:
        import ctypes
        from PIL import Image

        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        width, height = right - left, bottom - top
        if width <= 0 or height <= 0:
            return None
        hdc = win32gui.GetWindowDC(hwnd)
        memdc = win32gui.CreateCompatibleDC(hdc)
        bmp = win32gui.CreateCompatibleBitmap(hdc, width, height)
        win32gui.SelectObject(memdc, bmp)
        ok = bool(ctypes.windll.user32.PrintWindow(hwnd, memdc, 2))  # PW_RENDERFULLCONTENT
        image = None
        if ok:
            bits_size = width * height * 4
            buffer = ctypes.create_string_buffer(bits_size)
            gdi32 = ctypes.windll.gdi32
            gdi32.GetBitmapBits.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
            gdi32.GetBitmapBits.restype = ctypes.c_int
            copied = gdi32.GetBitmapBits(
                ctypes.c_void_p(int(bmp)), bits_size,
                ctypes.cast(buffer, ctypes.c_void_p),
            )
            if copied:
                image = Image.frombuffer(
                    "RGBX", (width, height), buffer.raw, "raw", "BGRX", 0, 1
                ).convert("RGB")
        return image
    except Exception:
        return None
    finally:
        if bmp is not None:
            try:
                win32gui.DeleteObject(bmp)
            except Exception:
                pass
        if memdc is not None:
            try:
                win32gui.DeleteDC(memdc)
            except Exception:
                pass
        if hdc is not None:
            try:
                win32gui.ReleaseDC(hwnd, hdc)
            except Exception:
                pass


def ocr_active_window(cfg: dict) -> tuple[Optional[str], str]:
    """OCR the foreground window's content. The image is deleted immediately."""
    if not cfg.get("ocr_enabled", True):
        return None, "ocr-off"
    if win32gui is None:
        return None, "win32-missing"
    try:
        from PIL import ImageGrab
    except Exception:
        return None, "pill-missing"

    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return None, "no-window"
    try:
        if win32gui.IsIconic(hwnd):
            return None, "window-minimized"
    except Exception:
        return None, "window-error"

    image = capture_window_image(hwnd)
    if image is None:
        # Fallback for windows that do not support PrintWindow.
        try:
            left, top, right, bottom = win32gui.GetClientRect(hwnd)
            if right <= left or bottom <= top:
                return None, "empty-window"
            p0 = win32gui.ClientToScreen(hwnd, (0, 0))
            p1 = win32gui.ClientToScreen(hwnd, (right - left, bottom - top))
        except Exception:
            return None, "window-error"
        bbox = (min(p0[0], p1[0]), min(p0[1], p1[1]),
                max(p0[0], p1[0]), max(p0[1], p1[1]))
        if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            return None, "empty-window"
        try:
            image = ImageGrab.grab(bbox=bbox, all_screens=True)
        except Exception as exc:
            return None, f"capture-error:{type(exc).__name__}"

    fd, tmp = tempfile.mkstemp(prefix="focus_ocr_", suffix=".png")
    os.close(fd)
    try:
        image.save(tmp)
        text, reason = ocr_image_file(tmp, cfg)
        if text:
            text = strip_monitor_overlay(text)
            if not text:
                return None, "ocr-empty-after-filter"
        return text, reason
    finally:
        try:
            os.unlink(tmp)
        except Exception:
            pass


def _task_terms(task_text: str) -> list[str]:
    stopwords = {
        "the", "and", "for", "with", "study", "studies", "homework", "project",
        "task", "chapter", "assignment", "revision", "reading",
    }
    words = re.findall(r"[^\W\d_]+", (task_text or "").lower(), flags=re.UNICODE)
    return list(dict.fromkeys(
        w for w in words if len(w) >= 3 and w not in stopwords
    ))


def _task_hits(text: str, task_text: str) -> int:
    low = (text or "").lower()
    return sum(1 for term in _task_terms(task_text) if term and term in low)


def text_signal(text: str, cfg: dict, task_text: str = "") -> tuple[Optional[bool], str, float]:
    # Do not let words like "nonstudy" or a file name containing "study"
    # count as a study signal.
    low = re.sub(r"non\s*study", "excluded_term", (text or "").lower(), flags=re.I)
    if not low.strip():
        return None, "ocr-empty", 0.0

    study_keys = [k.lower() for k in cfg.get("study_title_keywords", [])]
    nonstudy_keys = [k.lower() for k in cfg.get("nonstudy_title_keywords", [])]
    study_hits = sum(1 for k in study_keys if k and k in low)
    nonstudy_hits = sum(1 for k in nonstudy_keys if k and k in low)
    task_hits = _task_hits(low, task_text)

    if task_hits >= 1 and (study_hits > 0 or task_hits >= 2):
        return True, "ocr-task-match", min(0.95, 0.78 + 0.04 * min(task_hits, 4))
    if nonstudy_hits > 0 and study_hits < 2 and task_hits == 0:
        return False, "ocr-nonstudy-dominant", 0.78
    if study_hits > 0:
        confidence = min(0.92, 0.62 + 0.035 * min(study_hits, 8))
        return True, "ocr-study", confidence
    if nonstudy_hits > 0:
        return False, "ocr-nonstudy", 0.76
    return None, "ocr-unknown", 0.35


def classify(win: dict, cfg: dict, camera: Optional[bool] = None,
             ocr_text: Optional[str] = None,
             ocr_reason: str = "",
             phone_state: str = "none",
             phone_detail: str = "",
             phone_confidence: float = 0.0,
             task_text: str = "") -> tuple[Optional[bool], str, float]:
    """Decide a screen signal.

    True/False are screen signals, not proof of studying. Phone use is a
    separate signal and outranks the screen; a phone merely lying on the desk
    is not treated as off-task by itself.
    """
    title = (win.get("title") or "").lower()
    process = (win.get("process") or "").lower()

    if not title and not process:
        return False, "idle", 0.50

    excluded_processes = {p.lower() for p in cfg.get("excluded_processes", [])}
    if process in excluded_processes:
        return False, "excluded-app", 0.95

    # A phone confirmed in use is the strongest available signal. It outranks
    # a study window that happens to be open in the background.
    if phone_state == "use":
        return False, "phone-use", max(0.75, min(0.97, phone_confidence or 0.85))

    code_processes = {p.lower() for p in cfg.get("code_processes", [])}
    document_processes = {p.lower() for p in cfg.get("document_processes", [])}
    ai_chat_processes = {p.lower() for p in cfg.get("ai_chat_processes", [])}
    nonstudy_processes = {p.lower() for p in cfg.get("nonstudy_processes", [])}
    browsers = {p.lower() for p in cfg.get("browser_processes", [])}

    if not code_processes:
        code_processes = {
            "code.exe", "code - insiders.exe", "pycharm64.exe", "idea64.exe",
            "devenv.exe", "cursor.exe", "notepad++.exe",
        }
    if not document_processes:
        document_processes = {
            "obsidian.exe", "notion.exe", "winword.exe", "excel.exe",
            "powerpnt.exe", "acrobat.exe", "acrobatreader.exe",
            "notepad.exe", "wordpad.exe",
        }

    ocr_status: Optional[bool] = None
    ocr_confidence = 0.0
    if ocr_text:
        ocr_status, _ocr_reason, ocr_confidence = text_signal(ocr_text, cfg, task_text)

    study_keys = [k.lower() for k in cfg.get("study_title_keywords", [])]
    nonstudy_keys = [k.lower() for k in cfg.get("nonstudy_title_keywords", [])]
    study_hits = sum(1 for k in study_keys if k and k in title)
    nonstudy_hits = sum(1 for k in nonstudy_keys if k and k in title)

    if process in nonstudy_processes:
        return False, "nonstudy-app", 0.90

    if process in browsers:
        if ocr_status is True:
            return True, "browser-ocr-study", ocr_confidence
        if ocr_status is False:
            return False, "browser-ocr-nonstudy", ocr_confidence
        # No usable OCR: use the title, but never assume "a browser is study".
        if nonstudy_hits > study_hits:
            return False, "title-nonstudy", 0.74
        if "youtube" in title:
            if study_hits > 0:
                return True, "title-youtube-study", min(0.86, 0.66 + 0.03 * study_hits)
            return False, "youtube-entertainment", 0.72
        if study_hits > 0:
            return True, "title-study", 0.70
        if "chatgpt" in title or "openai" in title:
            return True, "chatgpt", 0.86
        return None, "browser-unknown", 0.40

    if process in code_processes:
        if ocr_status is True:
            return True, "code-ocr-study", ocr_confidence
        if ocr_status is False:
            return False, "code-ocr-nonstudy", ocr_confidence
        return True, "code-editor-open", 0.68

    if process in document_processes:
        if ocr_status is True:
            return True, "document-ocr-study", ocr_confidence
        if ocr_status is False:
            return False, "document-ocr-nonstudy", ocr_confidence
        # A blank/new document is not evidence of studying.
        return None, "document-open-unknown", 0.45

    if process in ai_chat_processes:
        if ocr_status is True:
            return True, "ai-chat-ocr-study", ocr_confidence
        if ocr_status is False:
            return False, "ai-chat-ocr-nonstudy", ocr_confidence
        return None, "ai-chat-unknown", 0.45

    if ocr_status is True:
        return True, "ocr-study", ocr_confidence
    if ocr_status is False:
        return False, "ocr-nonstudy", ocr_confidence
    # Generic app with no usable evidence: unknown, not a guess.
    return None, "app-unknown", 0.40


def combine_camera(screen_status: Optional[bool], camera: Optional[bool],
                   phone_state: str = "none",
                   phone_confidence: float = 0.0,
                   screen_reason: str = "") -> tuple[Optional[bool], str, float]:
    """Combine screen evidence with camera/phone evidence.

    Camera availability is never treated as distraction, and a phone on the
    desk is not automatically off-task. Only a confirmed phone-in-use is.
    """
    if phone_state == "use":
        return False, "phone-use", max(0.75, min(0.97, phone_confidence or 0.85))
    if screen_status is False:
        return False, "screen-nonstudy", 0.82
    if screen_status is True:
        reason = "screen-only"
        if phone_state == "present":
            reason = "screen+phone-on-desk"
        elif camera:
            reason = "screen+camera"
        return True, reason, 0.82
    if phone_state == "present":
        return None, "phone-on-desk-screen-unknown", 0.40
    if screen_reason and screen_reason != "uncertain":
        return None, screen_reason, 0.40
    if phone_state == "unavailable":
        return None, "camera-unavailable", 0.35
    return None, "uncertain", 0.35


def format_seconds(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m"
    return f"{m}m {s:02d}s"


def format_short(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m"
    return f"{s}s"


def dashboard_data() -> dict:
    """Read the local CSV log and return today/7-day/streak/recent data."""
    rows: list[dict] = []
    if LOG_PATH.exists():
        try:
            with LOG_PATH.open(newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        except Exception:
            rows = []

    def seconds(row: dict) -> float:
        try:
            return max(0.0, float(row.get("study_seconds") or 0))
        except Exception:
            return 0.0

    today_str = dt.date.today().isoformat()
    today_rows = [r for r in rows if (r.get("timestamp") or "").startswith(today_str)]
    today_seconds = seconds(today_rows[-1]) if today_rows else 0.0

    by_date: dict[str, float] = {}
    for row in rows:
        day = (row.get("timestamp") or "")[:10]
        if len(day) == 10:
            by_date[day] = max(by_date.get(day, 0.0), seconds(row))

    last7: list[tuple[str, float]] = []
    for offset in range(6, -1, -1):
        day = (dt.date.today() - dt.timedelta(days=offset)).isoformat()
        last7.append((day, by_date.get(day, 0.0)))

    streak = 0
    day = dt.date.today()
    if by_date.get(day.isoformat(), 0.0) <= 0:
        day -= dt.timedelta(days=1)
    while by_date.get(day.isoformat(), 0.0) > 0:
        streak += 1
        day -= dt.timedelta(days=1)

    recent: list[dict] = []
    for row in reversed(rows[-30:]):
        recent.append({
            "timestamp": row.get("timestamp") or "",
            "status": row.get("status") or "-",
            "reason": row.get("reason") or "-",
            "confidence": row.get("confidence") or "-",
            "process": row.get("process") or "-",
            "phone_state": row.get("phone_state") or "-",
        })

    today_phone_uses = sum(
        1 for r in today_rows
        if r.get("phone_state") == "use" and r.get("status") == "not-study"
    )
    today_unknown = sum(1 for r in today_rows if r.get("status") == "")

    return {
        "today_seconds": today_seconds,
        "last7": last7,
        "streak": streak,
        "recent": recent,
        "rows": len(rows),
        "today_phone_uses": today_phone_uses,
        "today_unknown": today_unknown,
    }


class Speaker:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.lock = threading.Lock()
        self.busy = False

    def speak(self, text: str) -> None:
        if not self.enabled or not text:
            return
        with self.lock:
            if self.busy:
                return
            self.busy = True

        def run() -> None:
            try:
                import pyttsx3
                engine = pyttsx3.init()
                engine.setProperty("rate", 170)
                engine.setProperty("volume", 1.0)
                engine.say(text)
                engine.runAndWait()
            except Exception as exc:
                print(f"TTS failed: {exc}", file=sys.stderr)
            finally:
                with self.lock:
                    self.busy = False

        threading.Thread(target=run, daemon=True).start()


def append_log(row: dict) -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        exists = LOG_PATH.exists()
        if exists:
            with LOG_PATH.open(newline="", encoding="utf-8") as f:
                header = next(csv.reader(f), [])
            required = {"timestamp", "status", "reason", "confidence", "process",
                        "window_title", "study_seconds", "goal_reached",
                        "ocr_status", "ocr_preview", "phone_state",
                        "phone_detail", "camera_live"}
            if not required.issubset(set(header)):
                backup = LOG_DIR / f"study_log_previous_{int(time.time())}.csv"
                LOG_PATH.replace(backup)
                exists = False
        with LOG_PATH.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "timestamp", "status", "reason", "confidence", "process",
                    "window_title", "study_seconds", "goal_reached",
                    "ocr_status", "ocr_preview",
                    "phone_state", "phone_detail", "camera_live",
                ],
            )
            if not exists:
                writer.writeheader()
            writer.writerow(row)
    except Exception as exc:
        print(f"log failed: {exc}", file=sys.stderr)


def do_check(cfg: dict, state: dict, speaker: Speaker, log: bool,
             force_ocr: bool = False) -> dict:
    now = time.time()
    if state.get("date") != today():
        state.update({
            "date": today(),
            "study_seconds": 0,
            "last_check": 0,
            "last_status": None,
            "last_reason": "",
            "last_confidence": 0.0,
            "paused_until": 0,
            "manual_study_until": 0,
            "snooze_until": 0,
            "last_reminder": 0,
            "nonstudy_streak": 0,
            "goal_reached": False,
            "ocr_status": "",
            "ocr_preview": "",
            "ocr_text": "",
            "ocr_reason": "",
            "last_ocr_check": 0,
            "camera_live": False,
            "phone_state": "",
            "phone_detail": "",
            "phone_confidence": 0.0,
            "phone_count": 0,
            "nonstudy_since": 0,
        })

    # Credit the previous signal interval. A long gap (app restart/sleep) is
    # not treated as study time; only a short hiccup gets the normal cap.
    if state.get("last_check"):
        gap = max(0.0, now - float(state["last_check"]))
        cap = float(cfg.get("max_credit_sec", 30))
        if gap <= cap:
            credit = gap
        elif gap <= cap * 2:
            credit = cap
        else:
            credit = 0.0
        paused = now < float(state.get("paused_until", 0))
        manual = now < float(state.get("manual_study_until", 0))
        if state.get("last_status") is True and not paused and not manual:
            state["study_seconds"] = float(state.get("study_seconds", 0)) + credit

    win = active_window()

    # One camera read gives liveness and optional phone confirmation.
    cp = camera_phone_check(cfg)
    camera = bool(cp.get("live"))
    phone_state = cp.get("state", "unavailable")
    phone_detail = cp.get("detail", "")
    phone_confidence = float(cp.get("confidence", 0.0) or 0.0)

    # OCR runs on its own slower schedule; the last text is reused between
    # OCR runs so a browser is not guessed from a title alone every 3 seconds.
    ocr_interval = max(30, int(cfg.get("ocr_interval_sec", cfg.get("check_interval_sec", 300))))
    ocr_due = force_ocr or (now - float(state.get("last_ocr_check", 0)) >= ocr_interval)
    if ocr_due:
        win_process = (win.get("process") or "").lower()
        excluded = {p.lower() for p in cfg.get("excluded_processes", [])}
        if win_process in excluded:
            ocr_text, ocr_reason = None, "excluded-app"
        else:
            ocr_text, ocr_reason = ocr_active_window(cfg)
        state["ocr_text"] = ocr_text or ""
        state["ocr_reason"] = ocr_reason
        state["ocr_status"] = "ok" if ocr_text else ocr_reason
        state["ocr_preview"] = clean_ocr_text(ocr_text, cfg.get("ocr_preview_chars", 300))
        state["last_ocr_check"] = now
    else:
        ocr_text = state.get("ocr_text") or ""
        ocr_reason = state.get("ocr_reason") or ""
        if ocr_text:
            state["ocr_status"] = "ok"

    status, reason, confidence = classify(
        win, cfg, camera, ocr_text or None, ocr_reason,
        phone_state, phone_detail, phone_confidence, cfg.get("current_task", ""),
    )
    status, reason, confidence = combine_camera(
        status, camera, phone_state, phone_confidence, reason
    )

    paused = now < float(state.get("paused_until", 0))
    manual = now < float(state.get("manual_study_until", 0))
    snoozed = now < float(state.get("snooze_until", 0))

    if paused:
        status, reason, confidence = None, "break-paused", 1.0
    elif manual:
        status, reason, confidence = True, "manual-study", 1.0

    if paused or manual or status is True:
        state["nonstudy_since"] = 0
        state["nonstudy_streak"] = 0
    else:
        if not state.get("nonstudy_since"):
            state["nonstudy_since"] = now
        state["nonstudy_streak"] = int(state.get("nonstudy_streak", 0)) + 1

    state["last_check"] = now
    state["last_status"] = status
    state["last_reason"] = reason
    state["last_confidence"] = confidence
    state["window_title"] = win.get("title", "")
    state["process"] = win.get("process", "")
    state["camera_live"] = camera
    if camera:
        state["camera_status"] = "yes"
    elif "camera-off" in phone_detail or "no-camera" in phone_detail or "camera-failed" in phone_detail:
        state["camera_status"] = "no"
    else:
        state["camera_status"] = "unknown"
    state["camera_reason"] = phone_detail
    state["phone_state"] = phone_state
    state["phone_detail"] = phone_detail
    state["phone_confidence"] = phone_confidence
    state["phone_count"] = int(cp.get("phone_count", 0) or 0)
    state["ocr_status"] = "ok" if ocr_text else (ocr_reason or "ocr-empty")
    state["ocr_preview"] = clean_ocr_text(ocr_text, cfg.get("ocr_preview_chars", 300))

    goal_seconds = float(cfg.get("daily_goal_min", 360)) * 60
    if float(state.get("study_seconds", 0)) >= goal_seconds:
        state["goal_reached"] = True

    grace_sec = float(cfg.get("grace_sec", 30))
    nonstudy_for = (
        now - float(state["nonstudy_since"])
        if state.get("nonstudy_since") else 0.0
    )
    should_remind = (
        not state.get("goal_reached")
        and not paused
        and not manual
        and not snoozed
        and status is not True
        and nonstudy_for >= grace_sec
        and (now - float(state.get("last_reminder", 0))) >= int(cfg.get("repeat_min", 15)) * 60
    )
    if should_remind:
        speaker.speak(str(cfg.get("reminder_text", "Bhai, padh le.")))
        state["last_reminder"] = now

    if log:
        row = {
            "timestamp": now_iso(),
            "status": "" if status is None else ("study" if status else "not-study"),
            "reason": reason,
            "confidence": f"{confidence:.2f}",
            "process": state.get("process", ""),
            "window_title": state.get("window_title", "") if cfg.get("log_window_title") else "",
            "study_seconds": f"{int(state.get('study_seconds', 0))}",
            "goal_reached": "yes" if state.get("goal_reached") else "no",
            "ocr_status": state.get("ocr_status", ""),
            "ocr_preview": state.get("ocr_preview", ""),
            "phone_state": phone_state,
            "phone_detail": phone_detail,
            "camera_live": "yes" if camera else "no",
        }
        append_log(row)

    save_state(state)
    return {
        "status": status,
        "reason": reason,
        "confidence": confidence,
        "study_seconds": float(state.get("study_seconds", 0)),
        "goal_reached": bool(state.get("goal_reached")),
        "paused": paused,
        "manual": manual,
        "snoozed": snoozed,
        "process": state.get("process", ""),
        "window_title": state.get("window_title", ""),
        "camera": state.get("camera_status", ""),
        "camera_live": camera,
        "camera_reason": state.get("camera_reason", ""),
        "phone_state": phone_state,
        "phone_detail": phone_detail,
        "phone_confidence": phone_confidence,
        "ocr_status": state.get("ocr_status", ""),
        "ocr_preview": state.get("ocr_preview", ""),
        "ocr_text": state.get("ocr_text", ""),
    }


class Overlay:
    def __init__(self, root, state: dict, cfg: dict, speaker: Speaker, stop_event: threading.Event):
        self.root = root
        self.state = state
        self.cfg = cfg
        self.speaker = speaker
        self.stop_event = stop_event
        self.bg = "#0b1220"
        self.text = "#e5e7eb"
        self.muted = "#94a3b8"
        self.green = "#22c55e"
        self.red = "#ef4444"
        self.amber = "#f59e0b"
        self.blue = "#38bdf8"
        self.purple = "#a78bfa"

        root.title("Study Monitor")
        root.geometry("500x560+%d+%d" % (
            max(20, root.winfo_screenwidth() - 540),
            60,
        ))
        root.attributes("-topmost", True)
        root.configure(bg=self.bg)
        root.protocol("WM_DELETE_WINDOW", self.stop)

        header = tk.Frame(root, bg=self.bg)
        header.pack(fill="x", padx=18, pady=(14, 6))
        self.title_label = tk.Label(header, text="Study Monitor", bg=self.bg, fg=self.text,
                                   font=("Segoe UI", 16, "bold"))
        self.title_label.pack(side="left")
        self.mood_label = tk.Label(header, text="😐", bg=self.bg, fg=self.muted,
                                  font=("Segoe UI", 16))
        self.mood_label.pack(side="left", padx=(10, 0))
        self.pill_label = tk.Label(header, text="MONITORING", bg="#14532d", fg="#bbf7d0",
                                  font=("Segoe UI", 8, "bold"), padx=8, pady=3)
        self.pill_label.pack(side="right")

        for widget in (header, self.title_label):
            widget.bind("<Button-1>", self.start_move)
            widget.bind("<B1-Motion>", self.on_move)

        main = tk.Frame(root, bg=self.bg)
        main.pack(fill="both", expand=True, padx=18, pady=(4, 8))

        left = tk.Frame(main, bg=self.bg)
        left.pack(side="left", padx=(0, 14))
        self.canvas = tk.Canvas(left, width=170, height=170, bg=self.bg, highlightthickness=0)
        self.canvas.pack()
        self.canvas.create_oval(12, 12, 158, 158, outline="#1e293b", width=10)
        self.ring = self.canvas.create_arc(12, 12, 158, 158, start=90, extent=-1,
                                          style="arc", outline=self.green, width=10)
        self.ring_text = self.canvas.create_text(85, 76, text="0m", fill=self.text,
                                                font=("Segoe UI", 19, "bold"))
        self.ring_sub = self.canvas.create_text(85, 112, text="/ 6h", fill=self.muted,
                                               font=("Segoe UI", 9))

        right = tk.Frame(main, bg=self.bg)
        right.pack(side="left", fill="both", expand=True)
        self.status_label = tk.Label(right, text="Checking...", bg=self.bg, fg=self.text,
                                    font=("Segoe UI", 13, "bold"), wraplength=260, justify="left")
        self.status_label.pack(anchor="w", pady=(2, 6))
        self.time_label = tk.Label(right, text="", bg=self.bg, fg=self.text,
                                  font=("Segoe UI", 12, "bold"))
        self.time_label.pack(anchor="w")
        self.remaining_label = tk.Label(right, text="", bg=self.bg, fg=self.muted,
                                       font=("Segoe UI", 10))
        self.remaining_label.pack(anchor="w", pady=(2, 8))
        self.next_label = tk.Label(right, text="", bg=self.bg, fg=self.muted,
                                  font=("Segoe UI", 9))
        self.next_label.pack(anchor="w")
        self.last_label = tk.Label(right, text="", bg=self.bg, fg=self.muted,
                                  font=("Segoe UI", 9), wraplength=260, justify="left")
        self.last_label.pack(anchor="w", pady=(6, 0))
        self.camera_label = tk.Label(right, text="", bg=self.bg, fg=self.muted,
                                    font=("Segoe UI", 9), wraplength=260, justify="left")
        self.camera_label.pack(anchor="w")
        self.ocr_label = tk.Label(right, text="", bg=self.bg, fg=self.muted,
                                 font=("Segoe UI", 8), wraplength=300, justify="left")
        self.ocr_label.pack(anchor="w", pady=(4, 0))

        self.hint_label = tk.Label(
            root,
            text="If the reading is wrong, use Study / Break / Snooze.",
            bg=self.bg, fg="#64748b", font=("Segoe UI", 9),
            wraplength=450, justify="center",
        )
        self.hint_label.pack(pady=(2, 8))

        btns = tk.Frame(root, bg=self.bg)
        btns.pack(fill="x", padx=18, pady=(0, 14))
        buttons = [
            ("Study 25m", self.study_override, "#16a34a", "#15803d"),
            ("Break 10m", self.pause_override, "#d97706", "#b45309"),
            ("Snooze 10m", self.snooze_override, "#7c3aed", "#6d28d9"),
            ("Dashboard", self.open_dashboard, "#4f46e5", "#4338ca"),
            ("Camera test", self.camera_test, "#0369a1", "#075985"),
            ("Settings", self.open_settings, "#334155", "#1e293b"),
            ("Test sound", self.test_sound, "#334155", "#1e293b"),
            ("Open log", self.open_log, "#334155", "#1e293b"),
            ("Stop", self.stop, "#b91c1c", "#991b1b"),
        ]
        for i, (text, command, bg, active) in enumerate(buttons):
            row, col = divmod(i, 3)
            tk.Button(
                btns, text=text, command=command, bg=bg, fg="white",
                activebackground=active, activeforeground="white",
                relief="flat", bd=0, height=2, font=("Segoe UI", 9, "bold"),
                wraplength=140,
            ).grid(row=row, column=col, padx=4, pady=4, sticky="ew")

        for col in range(3):
            btns.grid_columnconfigure(col, weight=1, uniform="btn")

        root.after(1000, self.refresh)
        root.after(1000, lambda: root.attributes("-topmost", True))

    def start_move(self, event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def on_move(self, event) -> None:
        self.root.geometry(f"+{self.root.winfo_pointerx() - self._drag_x}+"
                          f"{self.root.winfo_pointery() - self._drag_y}")

    def study_override(self) -> None:
        minutes = int(self.cfg.get("study_minutes", 25))
        self.state["manual_study_until"] = time.time() + minutes * 60
        self.state["paused_until"] = 0
        self.state["snooze_until"] = 0
        self.state["last_status"] = True
        self.state["last_reason"] = "manual-study-button"
        self.state["nonstudy_streak"] = 0
        save_state(self.state)

    def pause_override(self) -> None:
        minutes = int(self.cfg.get("break_minutes", 10))
        self.state["paused_until"] = time.time() + minutes * 60
        self.state["manual_study_until"] = 0
        self.state["snooze_until"] = 0
        self.state["last_status"] = None
        self.state["last_reason"] = "break-button"
        self.state["nonstudy_streak"] = 0
        save_state(self.state)

    def snooze_override(self) -> None:
        minutes = int(self.cfg.get("snooze_minutes", 10))
        self.state["snooze_until"] = time.time() + minutes * 60
        self.state["paused_until"] = 0
        self.state["manual_study_until"] = 0
        save_state(self.state)

    def test_sound(self) -> None:
        self.speaker.speak("This is a test. I am your study monitor.")

    def open_dashboard(self) -> None:
        from tkinter import ttk

        win = tk.Toplevel(self.root)
        win.title("Study Monitor — Dashboard")
        win.geometry("900x660")
        win.configure(bg=self.bg)
        win.transient(self.root)

        header = tk.Frame(win, bg=self.bg)
        header.pack(fill="x", padx=18, pady=(14, 4))
        tk.Label(header, text="Study Monitor — Dashboard", bg=self.bg, fg=self.text,
                 font=("Segoe UI", 16, "bold")).pack(side="left")
        tk.Label(header, text="local log · last 7 days", bg=self.bg, fg=self.muted,
                 font=("Segoe UI", 9)).pack(side="right")

        goal = float(self.cfg.get("daily_goal_min", 360)) * 60
        cards = tk.Frame(win, bg=self.bg)
        cards.pack(fill="x", padx=18, pady=(6, 6))

        card_specs = [
            ("Today", lambda d: f"{format_seconds(d['today_seconds'])} / {format_seconds(goal)}"),
            ("Remaining", lambda d: f"{format_seconds(max(0, goal - d['today_seconds']))}"),
            ("Streak", lambda d: f"{d['streak']} day" + ("" if d['streak'] == 1 else "s")),
            ("Phone uses", lambda d: f"{d.get('today_phone_uses', 0)} today"),
        ]
        value_labels: dict[str, tk.Label] = {}
        for i, (label, fn) in enumerate(card_specs):
            card = tk.Frame(cards, bg="#0f172a", padx=12, pady=10)
            card.grid(row=0, column=i, sticky="ew", padx=4)
            cards.grid_columnconfigure(i, weight=1, uniform="card")
            tk.Label(card, text=label, bg="#0f172a", fg=self.muted,
                     font=("Segoe UI", 9)).pack(anchor="w")
            value = tk.Label(card, text="—", bg="#0f172a", fg=self.text,
                             font=("Segoe UI", 14, "bold"))
            value.pack(anchor="w")
            value_labels[label] = value

        chart = tk.Canvas(win, width=860, height=210, bg=self.bg, highlightthickness=0)
        chart.pack(fill="x", padx=18, pady=(2, 4))

        def draw_chart(data: dict) -> None:
            chart.delete("all")
            left, right, top, bottom = 60, 20, 34, 46
            width = 860 - left - right
            height = 210 - top - bottom
            max_val = max([goal] + [secs for _, secs in data["last7"]] + [1.0])
            goal_y = bottom - (goal / max_val) * height
            chart.create_line(left, goal_y, 860 - right, goal_y, fill="#334155", dash=(4, 4))
            chart.create_text(left, goal_y - 8, text="goal", anchor="sw",
                             fill=self.muted, font=("Segoe UI", 8))
            bar_w = min(48, (width / 7) * 0.55)
            for i, (day, secs) in enumerate(data["last7"]):
                slot = width / 7
                x = left + i * slot + (slot - bar_w) / 2
                h = (secs / max_val) * height
                color = "#22c55e" if secs > 0 else "#1e293b"
                chart.create_rectangle(x, bottom - h, x + bar_w, bottom, fill=color, outline="")
                chart.create_text(x + bar_w / 2, bottom + 14, text=day[5:], fill=self.muted,
                                 font=("Segoe UI", 8))
            chart.create_text(left, 12, text="Last 7 days (daily total)",
                             anchor="w", fill=self.muted,
                             font=("Segoe UI", 9))

        table_frame = tk.Frame(win, bg=self.bg)
        table_frame.pack(fill="both", expand=True, padx=18, pady=(6, 8))
        tk.Label(table_frame, text="Recent checks", bg=self.bg, fg=self.text,
                 font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 4))

        style = ttk.Style(win)
        style.configure("Treeview", background="#0f172a", fieldbackground="#0f172a",
                        foreground=self.text, rowheight=24, borderwidth=0)
        style.configure("Treeview.Heading", background="#1e293b", foreground=self.text,
                        relief="flat")

        tree = ttk.Treeview(table_frame, columns=("timestamp", "status", "reason",
                                                 "confidence", "phone", "process"),
                            show="headings", height=11)
        for col, title, width in (
            ("timestamp", "Time", 150),
            ("status", "Status", 90),
            ("reason", "Reason", 180),
            ("confidence", "Conf", 80),
            ("phone", "Phone", 120),
            ("process", "Process", 180),
        ):
            tree.heading(col, text=title)
            tree.column(col, width=width, anchor="w")
        tree.pack(fill="both", expand=True)

        def refresh() -> None:
            data = dashboard_data()
            value_labels["Today"].config(text=card_specs[0][1](data))
            value_labels["Remaining"].config(text=card_specs[1][1](data))
            value_labels["Streak"].config(text=card_specs[2][1](data))
            value_labels["Phone uses"].config(text=card_specs[3][1](data))
            draw_chart(data)
            for item in tree.get_children():
                tree.delete(item)
            for row in data["recent"][:30]:
                tree.insert("", "end", values=(
                    row["timestamp"][:19],
                    row["status"],
                    row["reason"],
                    row["confidence"],
                    row["phone_state"],
                    row["process"],
                ))

        refresh()

        bottom = tk.Frame(win, bg=self.bg)
        bottom.pack(fill="x", padx=18, pady=(0, 14))
        tk.Button(bottom, text="Refresh", command=refresh, bg="#16a34a", fg="white",
                  activebackground="#15803d", relief="flat", width=12,
                  font=("Segoe UI", 9, "bold")).pack(side="right")
        tk.Button(bottom, text="Open log", command=self.open_log, bg="#334155", fg="white",
                  activebackground="#1e293b", relief="flat", width=12,
                  font=("Segoe UI", 9, "bold")).pack(side="right", padx=8)
        tk.Button(bottom, text="Close", command=win.destroy, bg="#334155", fg="white",
                  activebackground="#1e293b", relief="flat", width=12,
                  font=("Segoe UI", 9, "bold")).pack(side="right")

    def camera_test(self) -> None:
        def run() -> None:
            results = probe_cameras()
            lines: list[str] = []
            good: list[dict] = []
            for item in results:
                status = item.get("status")
                index = item.get("index")
                if status == "ok" and float(item.get("mean", 0)) >= 10:
                    good.append(item)
                    lines.append(
                        f"Index {index}: OK, {item.get('width')}x{item.get('height')}, "
                        f"mean {item['mean']}, {item.get('backend')}"
                    )
                elif status == "ok":
                    lines.append(f"Index {index}: opens but looks black/blank (mean {item['mean']})")
                else:
                    detail = f" ({item.get('detail')})" if item.get("detail") else ""
                    lines.append(f"Index {index}: {status}{detail}")

            if good:
                chosen = int(good[0]["index"])
                self.cfg["camera_index"] = chosen
                try:
                    CONFIG_PATH.write_text(
                        json.dumps(self.cfg, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    saved = f"Settings saved: camera_index={chosen}."
                except Exception as exc:
                    saved = f"Could not save settings: {exc}"
                message = (
                    "Camera test complete.\n\n"
                    + "\n".join(lines)
                    + "\n\n"
                    + saved
                    + "\n\nThe next check will use the new camera index."
                )
            else:
                message = (
                    "No clear camera found.\n\n"
                    + "\n".join(lines)
                    + "\n\nCheck Windows Settings > Privacy & security > Camera, "
                    "and try another USB port or camera."
                )
            self.root.after(0, lambda: messagebox.showinfo("Camera test", message))

        threading.Thread(target=run, daemon=True).start()

    def open_log(self) -> None:
        if LOG_PATH.exists():
            try:
                os.startfile(LOG_PATH)
            except Exception as exc:
                messagebox.showerror("Open log", f"Could not open the log:\n{exc}")
        else:
            messagebox.showinfo("Open log", "There is no log yet.")

    def open_settings(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Study Monitor - Settings")
        win.configure(bg=self.bg)
        win.transient(self.root)
        win.grab_set()
        win.resizable(False, False)

        tk.Label(win, text="Settings", bg=self.bg, fg=self.text,
                 font=("Segoe UI", 14, "bold")).pack(padx=16, pady=(14, 8), anchor="w")

        signal_seconds = max(1, int(self.cfg.get("signal_interval_sec", 3)))
        ocr_minutes = max(1, int(self.cfg.get("ocr_interval_sec",
                                              self.cfg.get("check_interval_sec", 300)) // 60))
        goal_hours = max(1, int(self.cfg.get("daily_goal_min", 360)) // 60)
        signal_var = tk.StringVar(value=str(signal_seconds))
        ocr_minutes_var = tk.StringVar(value=str(ocr_minutes))
        goal_var = tk.StringVar(value=str(goal_hours))
        reminder_var = tk.StringVar(value=self.cfg.get("reminder_text", ""))
        task_var = tk.StringVar(value=self.cfg.get("current_task", ""))
        camera_var = tk.BooleanVar(value=bool(self.cfg.get("camera_enabled")))
        phone_var = tk.BooleanVar(value=bool(self.cfg.get("phone_detection_enabled", True)))

        body = tk.Frame(win, bg=self.bg)
        body.pack(fill="x", padx=16)

        tk.Label(body, text="Signal check every (seconds)", bg=self.bg, fg=self.muted,
                 font=("Segoe UI", 10)).grid(row=0, column=0, sticky="w", pady=6)
        tk.Entry(body, textvariable=signal_var, width=8, bg="#0f172a", fg=self.text,
                 insertbackground=self.text, relief="flat").grid(row=0, column=1, sticky="e")

        tk.Label(body, text="Screen OCR every (minutes)", bg=self.bg, fg=self.muted,
                 font=("Segoe UI", 10)).grid(row=1, column=0, sticky="w", pady=6)
        tk.Entry(body, textvariable=ocr_minutes_var, width=8, bg="#0f172a", fg=self.text,
                 insertbackground=self.text, relief="flat").grid(row=1, column=1, sticky="e")

        tk.Label(body, text="Daily goal (hours)", bg=self.bg, fg=self.muted,
                 font=("Segoe UI", 10)).grid(row=2, column=0, sticky="w", pady=6)
        tk.Entry(body, textvariable=goal_var, width=8, bg="#0f172a", fg=self.text,
                 insertbackground=self.text, relief="flat").grid(row=2, column=1, sticky="e")

        tk.Label(body, text="What are you studying? (task/subject)", bg=self.bg, fg=self.muted,
                 font=("Segoe UI", 10)).grid(row=3, column=0, sticky="nw", pady=6)
        task_entry = tk.Entry(body, textvariable=task_var, width=44, bg="#0f172a",
                              fg=self.text, insertbackground=self.text, relief="flat")
        task_entry.grid(row=3, column=1, sticky="ew", pady=6)

        tk.Label(body, text="Reminder text", bg=self.bg, fg=self.muted,
                 font=("Segoe UI", 10)).grid(row=4, column=0, sticky="nw", pady=6)
        reminder_entry = tk.Entry(body, textvariable=reminder_var, width=44, bg="#0f172a",
                                  fg=self.text, insertbackground=self.text, relief="flat")
        reminder_entry.grid(row=4, column=1, sticky="ew", pady=6)

        tk.Checkbutton(body, text="Enable webcam/phone check (if a real camera exists)",
                       variable=camera_var, bg=self.bg, fg=self.text, activebackground=self.bg,
                       selectcolor="#0f172a", font=("Segoe UI", 9)).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=6)

        tk.Checkbutton(body, text="Enable phone detection (local YOLOv8n, no frames saved)",
                       variable=phone_var, bg=self.bg, fg=self.text, activebackground=self.bg,
                       selectcolor="#0f172a", font=("Segoe UI", 9)).grid(
            row=6, column=0, columnspan=2, sticky="w", pady=6)

        tk.Checkbutton(body, text="Enable screen OCR (read active window text)",
                       variable=ocr_var, bg=self.bg, fg=self.text, activebackground=self.bg,
                       selectcolor="#0f172a", font=("Segoe UI", 9)).grid(
            row=7, column=0, columnspan=2, sticky="w", pady=6)

        tk.Label(body, text="Study / Break / Snooze override minutes",
                 bg=self.bg, fg=self.muted, font=("Segoe UI", 10)).grid(
            row=8, column=0, columnspan=2, sticky="w", pady=(10, 2))
        tk.Label(
            body,
            text=(f"Study {int(self.cfg.get('study_minutes', 25))}m / "
                  f"Break {int(self.cfg.get('break_minutes', 10))}m / "
                  f"Snooze {int(self.cfg.get('snooze_minutes', 10))}m"),
            bg=self.bg, fg=self.text, font=("Segoe UI", 9),
        ).grid(row=9, column=0, columnspan=2, sticky="w", pady=(0, 8))

        def save() -> None:
            try:
                signal = int(str(signal_var.get()).strip())
                ocr_minutes_value = int(str(ocr_minutes_var.get()).strip())
                hours = int(str(goal_var.get()).strip())
            except ValueError:
                messagebox.showerror("Invalid setting", "Enter numbers.", parent=win)
                return
            if not 1 <= signal <= 30:
                messagebox.showerror("Invalid setting",
                                     "Signal check must be 1–30 seconds.", parent=win)
                return
            if not 1 <= ocr_minutes_value <= 120:
                messagebox.showerror("Invalid setting",
                                     "OCR interval must be 1–120 minutes.", parent=win)
                return
            if not 1 <= hours <= 12:
                messagebox.showerror("Invalid setting",
                                     "Daily goal must be 1–12 hours.", parent=win)
                return
            self.cfg["signal_interval_sec"] = signal
            self.cfg["ocr_interval_sec"] = ocr_minutes_value * 60
            self.cfg["check_interval_sec"] = ocr_minutes_value * 60
            self.cfg["daily_goal_min"] = hours * 60
            self.cfg["reminder_text"] = reminder_var.get().strip() or "You have not been studying for a while. Please pick up your work."
            self.cfg["current_task"] = task_var.get().strip()
            self.cfg["camera_enabled"] = bool(camera_var.get())
            self.cfg["phone_detection_enabled"] = bool(phone_var.get())
            self.cfg["ocr_enabled"] = bool(ocr_var.get())
            try:
                CONFIG_PATH.write_text(
                    json.dumps(self.cfg, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception as exc:
                messagebox.showerror("Save failed", str(exc), parent=win)
                return
            messagebox.showinfo("Settings saved", "The next check will use the new settings.", parent=win)
            win.destroy()

        row = tk.Frame(win, bg=self.bg)
        row.pack(fill="x", padx=16, pady=12)
        tk.Button(row, text="Save", command=save, bg="#16a34a", fg="white",
                  activebackground="#15803d", relief="flat", width=12,
                  font=("Segoe UI", 10, "bold")).pack(side="right")
        tk.Button(row, text="Close", command=win.destroy, bg="#334155", fg="white",
                  activebackground="#1e293b", relief="flat", width=12,
                  font=("Segoe UI", 10, "bold")).pack(side="right", padx=8)

        body.grid_columnconfigure(1, weight=1)
        win.bind("<Return>", lambda e: save())
        win.bind("<Escape>", lambda e: win.destroy())

    def stop(self) -> None:
        self.stop_event.set()
        try:
            self.root.destroy()
        except Exception:
            pass

    def refresh(self) -> None:
        try:
            now = time.time()
            status = self.state.get("last_status")
            reason = self.state.get("last_reason", "")
            seconds = float(self.state.get("study_seconds", 0))
            goal = float(self.cfg.get("daily_goal_min", 360)) * 60
            paused = now < float(self.state.get("paused_until", 0))
            manual = now < float(self.state.get("manual_study_until", 0))
            snoozed = now < float(self.state.get("snooze_until", 0))
            phone_state = self.state.get("phone_state", "")

            if self.state.get("goal_reached"):
                text, color = "Target complete!", self.green
                mood, pill_text, pill_bg, pill_fg = "🎉", "DONE", "#14532d", "#bbf7d0"
            elif paused:
                text, color = "Break / pause", self.blue
                mood, pill_text, pill_bg, pill_fg = "⏸", "PAUSED", "#0c4a6e", "#bae6fd"
            elif manual:
                text, color = "Manual study (your button)", self.purple
                mood, pill_text, pill_bg, pill_fg = "🙂", "MANUAL", "#3b0764", "#f3e8ff"
            elif snoozed:
                text, color = "Snoozed reminders", self.amber
                mood, pill_text, pill_bg, pill_fg = "😐", "SNOOZED", "#451a03", "#fde68a"
            elif phone_state == "use":
                text, color = "Phone detected — possible off-task", self.red
                mood, pill_text, pill_bg, pill_fg = "📱", "PHONE", "#450a0a", "#fecaca"
            elif status is True:
                if "phone-on-desk" in reason:
                    text, color = "On task — phone on desk", self.green
                else:
                    text, color = "On task (screen signal)", self.green
                mood, pill_text, pill_bg, pill_fg = "🙂", "ON TASK", "#14532d", "#bbf7d0"
            elif status is False:
                text, color = "Off-task", self.red
                mood, pill_text, pill_bg, pill_fg = "🙁", "OFF TASK", "#450a0a", "#fecaca"
            else:
                text, color = "Unknown — checking", self.amber
                mood, pill_text, pill_bg, pill_fg = "😐", "CHECK", "#451a03", "#fde68a"

            self.status_label.config(text=text, foreground=color)
            self.mood_label.config(text=mood)
            self.pill_label.config(text=pill_text, bg=pill_bg, fg=pill_fg)

            self.time_label.config(text=f"Today: {format_seconds(seconds)} / {format_seconds(goal)}")
            remaining = max(0, goal - seconds)
            self.remaining_label.config(text=f"Remaining: {format_seconds(remaining)}")

            last_check = float(self.state.get("last_check", 0) or 0)
            interval = max(1, int(self.cfg.get("signal_interval_sec", 3)))
            if last_check:
                next_seconds = max(0, int(last_check + interval - now))
                self.next_label.config(text=f"Next check: {next_seconds}s")
            else:
                self.next_label.config(text="Next check: --")

            process = self.state.get("process", "") or "window"
            title = self.state.get("window_title", "") or ""
            signal_age = max(0, int(now - last_check)) if last_check else 0
            if title:
                self.last_label.config(text=f"Last: {process} — {title} | {signal_age}s ago")
            else:
                self.last_label.config(text=f"Last: {process} — {reason} | {signal_age}s ago")

            phone_state = self.state.get("phone_state", "")
            phone_detail = self.state.get("phone_detail", "") or self.state.get("camera_reason", "")
            phone_conf = float(self.state.get("phone_confidence", 0.0) or 0.0)
            camera_live = bool(self.state.get("camera_live"))
            if phone_state == "use":
                cam_text = f"Camera/phone: LIVE — phone use ({phone_conf:.2f})"
            elif phone_state == "present":
                cam_text = f"Camera/phone: LIVE — phone on desk ({phone_conf:.2f})"
            elif phone_state == "none":
                cam_text = "Camera/phone: LIVE — no phone"
            elif camera_live:
                cam_text = f"Camera/phone: LIVE — {phone_detail}"
            else:
                cam_text = f"Camera/phone: off/unavailable — {phone_detail or 'no detail'}"
            self.camera_label.config(text=cam_text)

            ocr_preview = self.state.get("ocr_preview", "")
            ocr_status = self.state.get("ocr_status", "")
            task = self.cfg.get("current_task", "")
            prefix = f"Task: {task} | " if task else ""
            if phone_state == "use":
                evidence = f"Evidence: phone use detector ({phone_conf:.2f})"
            elif ocr_preview:
                evidence = f"{prefix}OCR {ocr_status}: {ocr_preview[:240]}"
            else:
                evidence = f"{prefix}No OCR text yet ({ocr_status or '--'})"
            self.ocr_label.config(text=evidence)

            progress = min(1.0, seconds / goal) if goal > 0 else 0
            self.canvas.itemconfigure(self.ring, outline=color)
            self.canvas.itemconfigure(
                self.ring,
                extent=-360 * progress if progress > 0 else -1,
            )
            self.canvas.itemconfigure(self.ring_text, text=format_short(seconds))
            self.canvas.itemconfigure(self.ring_sub, text=f"/ {format_short(goal)}")

            if self.state.get("goal_reached"):
                self.hint_label.config(text="Today's target reached. Nice work!")
            elif paused:
                self.hint_label.config(text="Break active: reminders and tracking are paused.")
            elif manual:
                self.hint_label.config(text="Manual study active: enjoy your time.")
            elif snoozed:
                self.hint_label.config(text="Snoozed: reminders off, tracking normal.")
            else:
                self.hint_label.config(
                    text="Set your current task in Settings for better readings. "
                         "If the reading is wrong, use Study / Break / Snooze."
                )
        except Exception:
            pass
        self.root.after(1000, self.refresh)


def run_ui(cfg: dict, speaker: Speaker, stop_event: threading.Event) -> None:
    state = load_state(cfg)
    try:
        from study_app import StudyMonitorApp
        app = StudyMonitorApp(state, cfg, speaker, stop_event)
    except Exception as exc:
        print(f"dashboard unavailable, falling back to overlay: {exc}", file=sys.stderr)
        root = tk.Tk()
        Overlay(root, state, cfg, speaker, stop_event)
        app = root
    monitor_thread = threading.Thread(
        target=monitor_loop,
        args=(cfg, state, speaker, stop_event, True),
        daemon=True,
    )
    monitor_thread.start()
    app.mainloop()


def monitor_loop(cfg: dict, state: dict, speaker: Speaker, stop_event: threading.Event, log: bool) -> None:
    signal_interval = max(1, int(cfg.get("signal_interval_sec", 3)))
    log_interval = max(1, int(cfg.get("log_interval_sec", 60)))
    last_log = 0.0
    while not stop_event.is_set():
        now = time.time()
        should_log = log and (now - last_log) >= log_interval
        try:
            do_check(cfg, state, speaker, log=should_log)
        except Exception as exc:
            print(f"check failed: {exc}", file=sys.stderr)
        if should_log:
            last_log = now
        if stop_event.wait(signal_interval):
            break


def run_console(cfg: dict, speaker: Speaker, stop_event: threading.Event, log: bool, max_checks: Optional[int]) -> None:
    state = load_state(cfg)
    count = 0
    last_log = 0.0
    signal_interval = max(1, int(cfg.get("signal_interval_sec", 3)))
    log_interval = max(1, int(cfg.get("log_interval_sec", 60)))
    while not stop_event.is_set():
        now = time.time()
        should_log = log and (now - last_log) >= log_interval
        result = do_check(cfg, state, speaker, log=should_log)
        if should_log:
            last_log = now
        print(
            f"[{now_iso()}] status={result['status']} reason={result['reason']} "
            f"study={format_seconds(result['study_seconds'])} "
            f"goal={'yes' if result['goal_reached'] else 'no'} "
            f"snoozed={result['snoozed']} "
            f"proc={result['process']!r} title={result['window_title']!r} "
            f"camera={result['camera_live']} phone={result['phone_state']} ({result['phone_detail']}) "
            f"ocr={result['ocr_status']} page={result['ocr_preview'][:200]!r}",
            flush=True,
        )
        count += 1
        if max_checks is not None and count >= max_checks:
            break
        if stop_event.wait(signal_interval):
            break


def main() -> None:
    parser = argparse.ArgumentParser(description="Local study monitor for Windows")
    parser.add_argument("--once", action="store_true", help="run one check and exit")
    parser.add_argument("--say", type=str, default=None, help="speak a test line and exit")
    parser.add_argument("--interval", type=int, default=None,
                        help="signal check interval in seconds (default 3)")
    parser.add_argument("--ocr-interval", type=int, default=None,
                        help="OCR interval in seconds (default 300)")
    parser.add_argument("--max-checks", type=int, default=None, help="stop after N checks")
    parser.add_argument("--no-sound", action="store_true", help="do not speak reminders")
    parser.add_argument("--no-log", action="store_true", help="do not write the CSV log")
    parser.add_argument("--camera", action="store_true", help="try webcam 0 (if installed)")
    parser.add_argument("--no-ocr", action="store_true", help="disable screen OCR")
    parser.add_argument("--console", action="store_true", help="console mode instead of overlay")
    args = parser.parse_args()

    cfg = load_config()
    if args.interval is not None:
        cfg["signal_interval_sec"] = max(1, args.interval)
    if args.ocr_interval is not None:
        cfg["ocr_interval_sec"] = max(30, args.ocr_interval)
    if args.camera:
        cfg["camera_enabled"] = True
    if args.no_ocr:
        cfg["ocr_enabled"] = False

    if args.say:
        Speaker(enabled=True).speak(args.say)
        time.sleep(4)
        return

    speaker = Speaker(enabled=not args.no_sound)
    stop_event = threading.Event()

    if args.once:
        state = load_state(cfg)
        result = do_check(cfg, state, speaker, log=not args.no_log, force_ocr=True)
        print(
            f"status={result['status']} reason={result['reason']} confidence={result['confidence']:.2f} "
            f"process={result['process']!r} title={result['window_title']!r} "
            f"camera={result['camera']} ({result['camera_reason']}) "
            f"phone={result['phone_state']} ({result['phone_detail']}) "
            f"ocr={result['ocr_status']} page={result['ocr_preview'][:300]!r} "
            f"study={format_seconds(result['study_seconds'])}"
        )
        return

    if not acquire_singleton():
        print("Study Monitor already running; refusing a second instance.")
        return

    if args.console:
        run_console(cfg, speaker, stop_event, log=not args.no_log, max_checks=args.max_checks)
        return

    run_ui(cfg, speaker, stop_event)


if __name__ == "__main__":
    main()
