"""Study Monitor - premium desktop UI.

The monitoring engine lives in study_monitor.py. This module provides the
front-end: a sidebar-driven dashboard, local analytics, an activity timeline,
grouped settings and a privacy centre. It reads the same CSV/state files that
the background monitor writes.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import shutil
import time
from pathlib import Path
from typing import Iterable, Optional

import tkinter as tk
from tkinter import messagebox, ttk

import study_monitor as engine

BASE = Path(__file__).resolve().parent
LOG_PATH = engine.LOG_PATH
STATE_PATH = engine.STATE_PATH
LOG_DIR = engine.LOG_DIR
CORRECTIONS_PATH = LOG_DIR / "corrections.csv"
EXPORT_DIR = LOG_DIR / "exports"
STARTUP_DIR = Path(
    os.environ.get("APPDATA", Path.home())
) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
STARTUP_VBS = STARTUP_DIR / "Study Monitor.vbs"
APP_VBS = BASE / "start_monitor.vbs"

APP_BG = "#0b1220"
SIDE_BG = "#08101d"
PANEL_BG = "#111c2e"
PANEL_BG_2 = "#0d1828"
BORDER = "#1e293b"
TEXT = "#e5e7eb"
MUTED = "#94a3b8"
FAINT = "#64748b"
ACCENT = "#6366f1"
ACCENT_2 = "#818cf8"
GREEN = "#22c55e"
RED = "#ef4444"
AMBER = "#f59e0b"
BLUE = "#38bdf8"
PURPLE = "#a78bfa"

FONT_FAMILY = "Segoe UI"
STATUS_COLORS = {
    "Study": GREEN,
    "Manual": PURPLE,
    "Non-study": RED,
    "Paused": BLUE,
    "Unknown": AMBER,
    "Corrected": ACCENT_2,
}


def font(size: int = 10, weight: str = "normal") -> tuple[str, int, str]:
    return (FONT_FAMILY, size, weight)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def format_short(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m"
    return f"{seconds}s"


def format_duration(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m"
    return f"{seconds}s"


def format_clock(ts: dt.datetime) -> str:
    return ts.strftime("%H:%M")


def format_date(ts: dt.datetime) -> str:
    return ts.strftime("%d %b")


def format_row_time(ts: dt.datetime) -> str:
    today = dt.date.today()
    if ts.date() == today:
        return ts.strftime("%H:%M")
    return ts.strftime("%d %b\n%H:%M")


def parse_ts(value: str) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromisoformat((value or "").strip())
    except Exception:
        return None


def read_corrections() -> list[dict]:
    if not CORRECTIONS_PATH.exists():
        return []
    try:
        with CORRECTIONS_PATH.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except Exception:
        return []


def append_correction(timestamp: str, process: str, original: str,
                     corrected: str, note: str = "") -> None:
    fields = [
        "timestamp", "process", "original_status", "corrected_status",
        "note", "corrected_at",
    ]
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        exists = CORRECTIONS_PATH.exists()
        with CORRECTIONS_PATH.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            if not exists:
                writer.writeheader()
            writer.writerow({
                "timestamp": timestamp,
                "process": process,
                "original_status": original,
                "corrected_status": corrected,
                "note": note,
                "corrected_at": dt.datetime.now().isoformat(timespec="seconds"),
            })
    except Exception as exc:
        print(f"correction save failed: {exc}", file=__import__("sys").stderr)


def remove_correction(timestamp: str, process: str) -> None:
    rows = read_corrections()
    kept = [
        r for r in rows
        if not (r.get("timestamp") == timestamp and r.get("process") == process)
    ]
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with CORRECTIONS_PATH.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["timestamp", "process", "original_status",
                            "corrected_status", "note", "corrected_at"],
            )
            writer.writeheader()
            writer.writerows(kept)
    except Exception as exc:
        print(f"correction delete failed: {exc}", file=__import__("sys").stderr)


def _correction_for(timestamp: str, process: str, corrections: list[dict]) -> Optional[dict]:
    for item in reversed(corrections):
        if item.get("timestamp") == timestamp and item.get("process") == process:
            return item
    return None


def load_log_rows() -> list[dict]:
    """Load the log, apply user corrections, and add parsed numeric fields."""
    rows: list[dict] = []
    if not LOG_PATH.exists():
        return rows
    try:
        with LOG_PATH.open(newline="", encoding="utf-8") as f:
            raw_rows = list(csv.DictReader(f))
    except Exception:
        return rows

    corrections = read_corrections()
    for raw in raw_rows:
        ts = parse_ts(raw.get("timestamp", ""))
        if ts is None:
            continue
        row = dict(raw)
        row["_ts"] = ts
        try:
            row["_study_seconds"] = max(0.0, float(raw.get("study_seconds") or 0))
        except Exception:
            row["_study_seconds"] = 0.0
        try:
            row["_confidence"] = max(0.0, min(1.0, float(raw.get("confidence") or 0)))
        except Exception:
            row["_confidence"] = 0.0

        original = (raw.get("status") or "").strip()
        correction = _correction_for(raw.get("timestamp", ""), raw.get("process", ""), corrections)
        if correction:
            row["_status"] = (correction.get("corrected_status") or original).strip()
            row["_reason"] = "user-corrected"
            row["_corrected"] = True
        else:
            row["_status"] = original
            row["_reason"] = (raw.get("reason") or "").strip()
            row["_corrected"] = False
        rows.append(row)
    rows.sort(key=lambda r: r["_ts"])
    return rows


def effective_label(row: dict) -> str:
    status = row.get("_status", "")
    reason = row.get("_reason", "").lower()
    if status == "study":
        if "manual" in reason:
            return "Manual"
        return "Study"
    if status == "not-study":
        return "Non-study"
    if status == "":
        if "break" in reason or "pause" in reason:
            return "Paused"
        return "Unknown"
    return "Unknown"


def effective_is_study(row: dict) -> bool:
    return effective_label(row) in {"Study", "Manual"}


def build_analysis(rows: list[dict], goal_minutes: int) -> dict:
    daily: dict[str, float] = {}
    app_counts: dict[str, float] = {}
    status_counts: dict[str, float] = {}
    sessions: list[dict] = []
    today = dt.date.today()
    today_rows = [r for r in rows if r["_ts"].date() == today]
    today_buckets = [None] * 48  # 30-minute buckets

    current: Optional[dict] = None
    previous_seconds = 0.0
    previous_ts: Optional[dt.datetime] = None
    break_seconds = 0.0

    def finish_current() -> None:
        nonlocal current
        if current and current["seconds"] >= 60:
            sessions.append(current)
        current = None

    for index, row in enumerate(rows):
        ts = row["_ts"]
        cumulative = row.get("_study_seconds", 0.0)
        delta = max(0.0, cumulative - previous_seconds)
        if index == 0:
            delta = 0.0
        gap = max(0.0, (ts - previous_ts).total_seconds()) if previous_ts else 0.0
        delta = min(delta, gap, 600.0)
        previous_seconds = cumulative
        previous_ts = ts

        label = effective_label(row)
        day = ts.date().isoformat()
        daily[day] = daily.get(day, 0.0) + (delta if effective_is_study(row) else 0.0)
        if effective_is_study(row):
            app_counts[row.get("process") or "unknown"] = (
                app_counts.get(row.get("process") or "unknown", 0.0) + delta
            )
            status_counts[label] = status_counts.get(label, 0.0) + delta

            bucket = (ts.hour * 2 + ts.minute // 30) if ts.date() == today else -1
            if 0 <= bucket < 48:
                today_buckets[bucket] = "Study"

            if current is None:
                current = {
                    "start": ts, "end": ts, "seconds": 0.0,
                    "apps": {row.get("process") or "unknown"},
                }
            elif (ts.date() != current["start"].date()
                  or (ts - current["end"]).total_seconds() > 180):
                finish_current()
                current = {
                    "start": ts, "end": ts, "seconds": 0.0,
                    "apps": {row.get("process") or "unknown"},
                }
            if current is not None:
                current["end"] = ts
                current["seconds"] += delta
                current["apps"].add(row.get("process") or "unknown")
        else:
            finish_current()
            if label == "Paused" and "break" in row.get("_reason", "").lower():
                break_seconds += min(max(gap, 0.0), 300.0)
            if 0 <= (ts.hour * 2 + ts.minute // 30) < 48 and ts.date() == today:
                bucket = ts.hour * 2 + ts.minute // 30
                if today_buckets[bucket] is None:
                    today_buckets[bucket] = "Paused" if label == "Paused" else "Non-study"

    finish_current()

    last7: list[tuple[str, float]] = []
    for offset in range(6, -1, -1):
        day = (dt.datetime.now() - dt.timedelta(days=offset)).date().isoformat()
        last7.append((day, daily.get(day, 0.0)))

    # Streak: consecutive days with any study time, ending today or yesterday.
    streak = 0
    cursor = dt.date.today()
    if daily.get(cursor.isoformat(), 0.0) <= 0:
        cursor -= dt.timedelta(days=1)
    while daily.get(cursor.isoformat(), 0.0) > 0:
        streak += 1
        cursor -= dt.timedelta(days=1)

    goal_seconds = max(1, goal_minutes) * 60
    recent_days = [
        (dt.datetime.now() - dt.timedelta(days=offset)).date().isoformat()
        for offset in range(13, -1, -1)
    ]
    consistent_days = sum(1 for day in recent_days if daily.get(day, 0.0) >= goal_seconds)
    goal_consistency = 100.0 * consistent_days / len(recent_days)
    best_day, best_seconds = max(daily.items(), key=lambda item: item[1], default=("", 0.0))

    # Today's focus sessions and break time.
    today_sessions = [
        s for s in sessions if s["start"].date() == today
    ]
    today_break = 0.0
    for row in today_rows:
        if effective_label(row) == "Paused" and "break" in row.get("_reason", "").lower():
            today_break += 60.0  # conservative: logs are written at roughly 1-minute intervals

    recent = list(reversed(rows[-40:]))

    return {
        "daily": daily,
        "last7": last7,
        "today_seconds": daily.get(today.isoformat(), 0.0),
        "status_counts_7d": status_counts,
        "app_counts": app_counts,
        "sessions": sessions,
        "today_sessions": today_sessions,
        "break_seconds": today_break,
        "streak": streak,
        "best_day": best_day,
        "best_seconds": best_seconds,
        "goal_consistency": goal_consistency,
        "today_buckets": today_buckets,
        "recent": recent,
        "rows": len(rows),
        "today_rows": today_rows,
    }


def sync_startup(enabled: bool) -> None:
    STARTUP_DIR.mkdir(parents=True, exist_ok=True)
    if enabled:
        if APP_VBS.exists():
            shutil.copy2(APP_VBS, STARTUP_VBS)
    else:
        try:
            if STARTUP_VBS.exists():
                STARTUP_VBS.unlink()
        except Exception:
            pass


def startup_enabled() -> bool:
    return STARTUP_VBS.exists()


class Card(tk.Frame):
    def __init__(self, master, bg: str = PANEL_BG, border: str = BORDER):
        super().__init__(master, bg=bg, highlightbackground=border, highlightthickness=1)


class Page(tk.Frame):
    def __init__(self, master: tk.Misc, app: "StudyMonitorApp", title: str, subtitle: str):
        super().__init__(master, bg=APP_BG)
        self.app = app
        self.title_text = title
        self.subtitle_text = subtitle
        self.header = tk.Frame(self, bg=APP_BG)
        self.header.pack(fill="x", padx=24, pady=(18, 8))
        tk.Label(self.header, text=title, bg=APP_BG, fg=TEXT,
                 font=font(21, "bold")).pack(side="left")
        tk.Label(self.header, text=subtitle, bg=APP_BG, fg=MUTED,
                 font=font(10)).pack(side="left", padx=(12, 0), pady=(4, 0))
        self.body = tk.Frame(self, bg=APP_BG)
        self.body.pack(fill="both", expand=True, padx=24, pady=(0, 18))

    def refresh(self) -> None:
        pass


class NavItem(tk.Frame):
    def __init__(self, parent: tk.Misc, app: "StudyMonitorApp", key: str, label: str, icon: str):
        super().__init__(parent, bg=SIDE_BG, cursor="hand2")
        self.app = app
        self.key = key
        self.inner_bg = SIDE_BG
        self.active_bg = "#101c2f"
        self._active = False

        self.indicator = tk.Frame(self, bg=SIDE_BG, width=3)
        self.indicator.pack(side="left", fill="y")
        self.inner = tk.Frame(self, bg=SIDE_BG)
        self.inner.pack(side="left", fill="both", expand=True, padx=10, pady=9)
        self.dot = tk.Frame(self.inner, bg=SIDE_BG, width=7, height=7)
        self.dot.pack(side="left", padx=(0, 9))
        self.icon_label = tk.Label(self.inner, text=icon, bg=SIDE_BG, fg=MUTED,
                                  font=font(11))
        self.icon_label.pack(side="left", padx=(0, 7))
        self.label = tk.Label(self.inner, text=label, bg=SIDE_BG, fg=MUTED,
                             font=font(10, "bold"), anchor="w")
        self.label.pack(side="left", fill="x", expand=True)

        for widget in (self, self.indicator, self.inner, self.dot,
                       self.icon_label, self.label):
            widget.bind("<Button-1>", lambda _e, k=key: app.show_page(k))
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
        self.set_active(False)

    def _set_bg(self, color: str) -> None:
        for widget in (self, self.inner, self.dot, self.icon_label, self.label):
            try:
                widget.configure(bg=color)
            except tk.TclError:
                pass

    def _on_enter(self, _event=None) -> None:
        if not self._active:
            self._set_bg("#0d1929")

    def _on_leave(self, _event=None) -> None:
        if not self._active:
            self._set_bg(SIDE_BG)

    def set_active(self, active: bool) -> None:
        self._active = active
        bg = self.active_bg if active else SIDE_BG
        self._set_bg(bg)
        self.indicator.configure(bg=ACCENT if active else SIDE_BG)
        self.dot.configure(bg=ACCENT if active else SIDE_BG)
        self.label.configure(fg=TEXT if active else MUTED)
        self.icon_label.configure(fg=ACCENT_2 if active else MUTED)


class StatCard(tk.Frame):
    def __init__(self, master, title: str, value: str, sub: str = "",
                 accent: str = ACCENT):
        super().__init__(master, bg=PANEL_BG, highlightbackground=BORDER,
                        highlightthickness=1)
        tk.Frame(self, bg=accent, height=2).pack(fill="x", side="top")
        tk.Label(self, text=title.upper(), bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(10, 0))
        self.value = tk.Label(self, text=value, bg=PANEL_BG, fg=TEXT,
                            font=font(19, "bold"), anchor="w")
        self.value.pack(fill="x", padx=14, pady=(2, 0))
        self.sub = tk.Label(self, text=sub, bg=PANEL_BG, fg=MUTED,
                          font=font(9), anchor="w", justify="left")
        self.sub.pack(fill="x", padx=14, pady=(2, 12))


class OverviewPage(Page):
    def __init__(self, app: "StudyMonitorApp"):
        super().__init__(app.content, app, "Overview", "A calm view of your focus today.")
        self.live = tk.Label(self.header, text="LIVE", bg=APP_BG, fg=GREEN,
                           font=font(8, "bold"), padx=8, pady=3)
        self.live.pack(side="right", padx=(12, 0))

        stats = tk.Frame(self.body, bg=APP_BG)
        stats.pack(fill="x", pady=(4, 10))
        for col in range(4):
            stats.grid_columnconfigure(col, weight=1, uniform="stat")
        self.stat_study = StatCard(stats, "Today's study", "0s",
                                 "of your daily goal", GREEN)
        self.stat_study.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.stat_goal = StatCard(stats, "Goal progress", "0%",
                                "remaining", ACCENT)
        self.stat_goal.grid(row=0, column=1, sticky="nsew", padx=6)
        self.stat_monitor = StatCard(stats, "Monitoring", "Idle",
                                   "Waiting for a window", BLUE)
        self.stat_monitor.grid(row=0, column=2, sticky="nsew", padx=6)
        self.stat_app = StatCard(stats, "Current app", "No active window",
                               "Waiting for monitoring", MUTED)
        self.stat_app.grid(row=0, column=3, sticky="nsew", padx=(6, 0))

        middle = tk.Frame(self.body, bg=APP_BG)
        middle.pack(fill="both", expand=True, pady=(0, 10))
        middle.grid_columnconfigure(0, weight=3)
        middle.grid_columnconfigure(1, weight=2)
        middle.grid_rowconfigure(0, weight=1)

        timeline_card = Card(middle)
        timeline_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(timeline_card, text="TODAY'S TIMELINE", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 4))
        self.timeline_canvas = tk.Canvas(timeline_card, bg=PANEL_BG_2,
                                       highlightthickness=0, height=150)
        self.timeline_canvas.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        right = tk.Frame(middle, bg=APP_BG)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(0, weight=3)
        right.grid_rowconfigure(1, weight=0)

        focus_card = Card(right)
        focus_card.grid(row=0, column=0, sticky="nsew")
        tk.Label(focus_card, text="FOCUS SESSIONS", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 6))
        self.sessions_box = tk.Frame(focus_card, bg=PANEL_BG)
        self.sessions_box.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        break_card = Card(right)
        break_card.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        tk.Label(break_card, text="BREAK TIME", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 2))
        self.break_value = tk.Label(break_card, text="0m", bg=PANEL_BG, fg=AMBER,
                                  font=font(18, "bold"), anchor="w")
        self.break_value.pack(fill="x", padx=14, pady=(0, 10))

        bottom = tk.Frame(self.body, bg=APP_BG)
        bottom.pack(fill="x")
        bottom.grid_columnconfigure(0, weight=3)
        bottom.grid_columnconfigure(1, weight=2)
        recent_card = Card(bottom)
        recent_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(recent_card, text="RECENT ACTIVITY", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 6))
        self.recent_box = tk.Frame(recent_card, bg=PANEL_BG)
        self.recent_box.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        details_card = Card(bottom)
        details_card.grid(row=0, column=1, sticky="nsew")
        tk.Label(details_card, text="MONITORING DETAILS", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 6))
        self.detail_box = tk.Frame(details_card, bg=PANEL_BG)
        self.detail_box.pack(fill="x", padx=10, pady=(0, 10))
        self.ctrl_study = tk.Button(details_card, text="Study 25m", command=self.override_study,
                                  bg=GREEN, fg="#052e16", activebackground="#16a34a",
                                  activeforeground="#052e16", font=font(9, "bold"),
                                  relief="flat", bd=0, padx=10, pady=7, cursor="hand2")
        self.ctrl_study.pack(fill="x", padx=14, pady=(0, 6))
        self.ctrl_break = tk.Button(details_card, text="Break 10m", command=self.override_break,
                                  bg="#0d2333", fg=BLUE, activebackground="#123147",
                                  activeforeground=BLUE, font=font(9, "bold"),
                                  relief="flat", bd=0, padx=10, pady=7, cursor="hand2")
        self.ctrl_break.pack(fill="x", padx=14, pady=(0, 6))
        self.ctrl_snooze = tk.Button(details_card, text="Snooze 10m", command=self.override_snooze,
                                  bg="#2a2110", fg=AMBER, activebackground="#3a2c12",
                                  activeforeground=AMBER, font=font(9, "bold"),
                                  relief="flat", bd=0, padx=10, pady=7, cursor="hand2")
        self.ctrl_snooze.pack(fill="x", padx=14, pady=(0, 12))

    def override_study(self) -> None:
        self.app.override_study()

    def override_break(self) -> None:
        self.app.override_break()

    def override_snooze(self) -> None:
        self.app.override_snooze()

    def refresh(self) -> None:
        analysis = self.app.analysis
        state = self.app.state
        cfg = self.app.cfg
        today_seconds = analysis.get("today_seconds", 0.0)
        goal_seconds = max(1, int(cfg.get("daily_goal_min", 360))) * 60
        percent = 100.0 * today_seconds / goal_seconds
        remaining = max(0, goal_seconds - today_seconds)

        self.stat_study.value.configure(text=format_duration(today_seconds))
        self.stat_study.sub.configure(text=f"of {format_duration(goal_seconds)} goal")
        self.stat_goal.value.configure(text=f"{percent:.0f}%")
        self.stat_goal.sub.configure(text=(
            f"{format_duration(remaining)} remaining" if remaining else "Goal reached"
        ))
        self.stat_goal.value.configure(fg=GREEN if remaining <= 0 else TEXT)

        now = time.time()
        paused = now < float(state.get("paused_until", 0))
        manual = now < float(state.get("manual_study_until", 0))
        snoozed = now < float(state.get("snooze_until", 0))
        status = "Monitoring"
        color = GREEN
        if paused:
            status, color = "Paused", BLUE
        elif manual:
            status, color = "Manual", PURPLE
        elif snoozed:
            status, color = "Snoozed", AMBER
        elif state.get("last_status") is True:
            status, color = "Monitoring", GREEN
        elif state.get("last_status") is False:
            status, color = "Not studying", RED
        else:
            status, color = "Idle", MUTED
        self.stat_monitor.value.configure(text=status, fg=color)
        self.stat_monitor.sub.configure(text=state.get("last_reason") or "Waiting for a window")
        process = state.get("process") or "No active window"
        title = state.get("window_title") or ""
        self.stat_app.value.configure(text=process[:28])
        self.stat_app.sub.configure(text=(title[:48] + "…") if len(title) > 48 else (title or "Waiting for a window"))

        self.live.configure(text="LIVE" if state.get("last_check") else "IDLE")
        self.live.configure(fg=GREEN if state.get("last_check") else FAINT)
        self.draw_timeline(self.timeline_canvas, analysis.get("today_buckets", [None] * 48))
        self.render_sessions(analysis)
        self.render_recent(analysis)
        self.render_details(state)

    def render_sessions(self, analysis: dict) -> None:
        for child in self.sessions_box.winfo_children():
            child.destroy()
        sessions = analysis.get("today_sessions", [])[:4]
        if not sessions:
            tk.Label(self.sessions_box, text="No completed focus session yet.",
                    bg=PANEL_BG, fg=FAINT, font=font(9), anchor="w").pack(fill="x")
            return
        for session in sessions:
            row = tk.Frame(self.sessions_box, bg=PANEL_BG)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=format_duration(session.get("seconds", 0)),
                    bg=PANEL_BG, fg=GREEN, font=font(10, "bold"), width=9,
                    anchor="w").pack(side="left")
            tk.Label(row, text=f"{session['start'].strftime('%H:%M')} – {session['end'].strftime('%H:%M')}",
                    bg=PANEL_BG, fg=MUTED, font=font(9)).pack(side="left", padx=(6, 0))
            apps = ", ".join(sorted(session.get("apps", set()))[:2])
            tk.Label(row, text=apps[:28], bg=PANEL_BG, fg=FAINT, font=font(8),
                    anchor="e").pack(side="right")

    def render_recent(self, analysis: dict) -> None:
        for child in self.recent_box.winfo_children():
            child.destroy()
        rows = analysis.get("recent", [])[:8]
        if not rows:
            tk.Label(self.recent_box, text="No activity recorded yet.",
                    bg=PANEL_BG, fg=FAINT, font=font(9), anchor="w").pack(fill="x")
            return
        for row in rows:
            label = effective_label(row)
            color = STATUS_COLORS.get(label, MUTED)
            line = tk.Frame(self.recent_box, bg=PANEL_BG)
            line.pack(fill="x", pady=2)
            tk.Frame(line, bg=color, width=6, height=6).pack(side="left", padx=(0, 8))
            tk.Label(line, text=format_row_time(row["_ts"]), bg=PANEL_BG, fg=MUTED,
                    font=font(8), width=10, anchor="w").pack(side="left")
            tk.Label(line, text=(row.get("process") or "unknown")[:22], bg=PANEL_BG,
                    fg=TEXT, font=font(9), anchor="w").pack(side="left", padx=(6, 0))
            tk.Label(line, text=label, bg=PANEL_BG, fg=color, font=font(7, "bold"),
                    padx=5, pady=1).pack(side="right")

    def render_details(self, state: dict) -> None:
        for child in self.detail_box.winfo_children():
            child.destroy()
        rows = [
            ("Current task", (state.get("window_title") or state.get("process") or "No active window")),
            ("OCR", str(state.get("ocr_status") or "unknown")),
            ("Camera", str(state.get("camera_status") or "unknown")),
            ("Phone detection", str(state.get("phone_status") or "unknown")),
            ("Last check", format_row_time(dt.datetime.fromtimestamp(float(state.get("last_check") or 0)))
            if float(state.get("last_check") or 0) else "Not yet"),
        ]
        for label, value in rows:
            wrap = tk.Frame(self.detail_box, bg=PANEL_BG)
            wrap.pack(fill="x", pady=2)
            tk.Label(wrap, text=label, bg=PANEL_BG, fg=FAINT, font=font(8),
                    anchor="w").pack(side="left")
            tk.Label(wrap, text=str(value)[:54], bg=PANEL_BG, fg=MUTED, font=font(9),
                    anchor="e").pack(side="right")

    def draw_timeline(self, canvas: tk.Canvas, buckets: list) -> None:
        draw_timeline(canvas, buckets, "No activity logged yet today")


class AnalyticsPage(Page):
    def __init__(self, app: "StudyMonitorApp"):
        super().__init__(app.content, app, "Analytics", "Trends calculated from your local monitoring log.")
        self.body.grid_columnconfigure(0, weight=2)
        self.body.grid_columnconfigure(1, weight=1)
        self.body.grid_rowconfigure(1, weight=1)
        self.body.grid_rowconfigure(2, weight=1)

        top = tk.Frame(self.body, bg=APP_BG)
        top.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        top.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="stat")
        self.analytics_today = StatCard(top, "Today", "0s", "study time", GREEN)
        self.analytics_today.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.analytics_week = StatCard(top, "Last 7 days", "0s", "total study time", ACCENT)
        self.analytics_week.grid(row=0, column=1, sticky="nsew", padx=6)
        self.analytics_best = StatCard(top, "Best day", "—", "no data yet", PURPLE)
        self.analytics_best.grid(row=0, column=2, sticky="nsew", padx=6)
        self.analytics_consistency = StatCard(top, "Goal consistency", "—",
                                            "last 14 days", BLUE)
        self.analytics_consistency.grid(row=0, column=3, sticky="nsew", padx=(6, 0))

        weekly_card = Card(self.body)
        weekly_card.grid(row=1, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        tk.Label(weekly_card, text="WEEKLY STUDY TREND", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 4))
        self.weekly_canvas = tk.Canvas(weekly_card, bg=PANEL_BG_2, highlightthickness=0)
        self.weekly_canvas.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        donut_card = Card(self.body)
        donut_card.grid(row=1, column=1, sticky="nsew", pady=(0, 8))
        tk.Label(donut_card, text="STUDY / NON-STUDY MIX", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 4))
        self.donut_canvas = tk.Canvas(donut_card, bg=PANEL_BG_2, highlightthickness=0)
        self.donut_canvas.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        apps_card = Card(self.body)
        apps_card.grid(row=2, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(apps_card, text="APPLICATION-WISE STUDY TIME", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 4))
        self.apps_canvas = tk.Canvas(apps_card, bg=PANEL_BG_2, highlightthickness=0)
        self.apps_canvas.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        focus_card = Card(self.body)
        focus_card.grid(row=2, column=1, sticky="nsew")
        tk.Label(focus_card, text="FOCUS & GOAL CONSISTENCY", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 6))
        self.focus_box = tk.Frame(focus_card, bg=PANEL_BG)
        self.focus_box.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self._analytics_late = True
        self.after(150, self._draw_late)

    def refresh(self) -> None:
        analysis = self.app.analysis
        goal_seconds = max(1, int(self.app.cfg.get("daily_goal_min", 360))) * 60
        today_seconds = analysis.get("today_seconds", 0.0)
        week_seconds = sum(value for _day, value in analysis.get("last7", []))
        best_seconds = analysis.get("best_seconds", 0.0)
        self.analytics_today.value.configure(text=format_duration(today_seconds))
        self.analytics_week.value.configure(text=format_duration(week_seconds))
        self.analytics_best.value.configure(text=format_duration(best_seconds))
        self.analytics_best.sub.configure(text=analysis.get("best_day") or "no data yet")
        self.analytics_consistency.value.configure(text=f"{analysis.get('goal_consistency', 0):.0f}%")
        self.analytics_consistency.sub.configure(
            text=f"{analysis.get('streak', 0)}-day streak"
        )

        weekly = []
        for day, value in analysis.get("last7", []):
            try:
                label = dt.datetime.fromisoformat(day).strftime("%a")
            except Exception:
                label = day
            weekly.append((label, value))
        draw_bar_chart(self.weekly_canvas, weekly, ACCENT, "No study data yet")

        status_counts = analysis.get("status_counts_7d", {})
        total_status = sum(status_counts.values()) or 1
        segments = []
        for label, color in (
            ("Study", GREEN), ("Manual", PURPLE), ("Paused", AMBER),
            ("Non-study", RED), ("Unknown", MUTED),
        ):
            value = status_counts.get(label, 0.0)
            if value > 0:
                segments.append((label, value, color))
        draw_donut(
            self.donut_canvas, segments,
            "Study mix", format_short(status_counts.get("Study", 0.0) + status_counts.get("Manual", 0.0)),
        )

        apps = sorted(
            analysis.get("app_counts", {}).items(),
            key=lambda item: item[1], reverse=True,
        )[:8]
        draw_app_bars(self.apps_canvas, apps, ACCENT, "No app time yet")

        for child in self.focus_box.winfo_children():
            child.destroy()
        sessions = analysis.get("sessions", [])[-5:]
        if not sessions:
            tk.Label(self.focus_box, text="No focus sessions recorded yet.",
                    bg=PANEL_BG, fg=FAINT, font=font(9), anchor="w").pack(fill="x")
        else:
            for session in reversed(sessions):
                row = tk.Frame(self.focus_box, bg=PANEL_BG)
                row.pack(fill="x", pady=3)
                tk.Label(row, text=format_duration(session.get("seconds", 0)),
                        bg=PANEL_BG, fg=GREEN, font=font(10, "bold"), width=9,
                        anchor="w").pack(side="left")
                tk.Label(row, text=session["start"].strftime("%d %b %H:%M"),
                        bg=PANEL_BG, fg=MUTED, font=font(8)).pack(side="left", padx=(6, 0))
            tk.Label(self.focus_box, text=f"{analysis.get('streak', 0)}-day streak",
                    bg=PANEL_BG, fg=ACCENT_2, font=font(9, "bold"), anchor="w").pack(
                        fill="x", pady=(8, 0))

    def _draw_late(self) -> None:
        # Some canvases need one layout cycle before their real size is known.
        if not self._analytics_late:
            return
        self._analytics_late = False
        self.refresh()


class ActivityPage(Page):
    def __init__(self, app: "StudyMonitorApp"):
        super().__init__(app.content, app, "Activity History", "Review every check and correct mistakes when needed.")
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_columnconfigure(1, weight=0)
        self.body.grid_rowconfigure(1, weight=1)

        toolbar = tk.Frame(self.body, bg=APP_BG)
        toolbar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        tk.Label(toolbar, text="Search", bg=APP_BG, fg=MUTED, font=font(9)).pack(side="left", pady=6)
        self.search_var = tk.StringVar()
        self.search = make_entry(toolbar, self.search_var, 30)
        self.search.pack(side="left", padx=(8, 12), pady=4)
        tk.Label(toolbar, text="Classify", bg=APP_BG, fg=MUTED, font=font(9)).pack(side="left", pady=6)
        self.filter_var = tk.StringVar(value="All classifications")
        self.filter = ttk.Combobox(toolbar, textvariable=self.filter_var, width=22, state="readonly",
                                 values=["All classifications", "Study", "Manual", "Non-study",
                                         "Paused", "Unknown", "Corrected"])
        self.filter.pack(side="left", padx=(8, 12), pady=4)
        self.filter.bind("<<ComboboxSelected>>", lambda _e: self.refresh_table())
        tk.Button(toolbar, text="Refresh", command=self.refresh_table, bg=PANEL_BG_2, fg=TEXT,
                 activebackground=BORDER, activeforeground=TEXT, font=font(9, "bold"),
                 relief="flat", bd=0, padx=12, pady=6, cursor="hand2").pack(side="left", padx=4)
        tk.Button(toolbar, text="Export CSV", command=self.export_visible, bg="#0d2333", fg=BLUE,
                 activebackground="#123147", activeforeground=BLUE, font=font(9, "bold"),
                 relief="flat", bd=0, padx=12, pady=6, cursor="hand2").pack(side="left", padx=4)
        self.status_label = tk.Label(toolbar, text="", bg=APP_BG, fg=FAINT, font=font(9))
        self.status_label.pack(side="right", padx=8)

        table_card = Card(self.body)
        table_card.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(table_card, text="MONITORING HISTORY", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 6))
        wrap = tk.Frame(table_card, bg=PANEL_BG)
        wrap.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.tree = ttk.Treeview(wrap, columns=("time", "app", "title", "class", "reason", "ocr"),
                               show="headings", style="Dark.Treeview", selectmode="browse")
        headings = {
            "time": ("Time", 86), "app": ("Application", 130), "title": ("Window title", 280),
            "class": ("Class", 100), "reason": ("Detection reason", 210), "ocr": ("OCR", 110),
        }
        for key, (text, width) in headings.items():
            self.tree.heading(key, text=text)
            self.tree.column(key, width=width, anchor="w" if key in {"app", "title", "reason", "ocr"} else "center")
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        detail_card = Card(self.body)
        detail_card.grid(row=1, column=1, sticky="nsew")
        tk.Label(detail_card, text="ENTRY DETAILS", bg=PANEL_BG, fg=FAINT,
                font=font(8, "bold"), anchor="w").pack(fill="x", padx=14, pady=(12, 6))
        self.detail_title = tk.Label(detail_card, text="Select a log entry", bg=PANEL_BG,
                                   fg=TEXT, font=font(14, "bold"), anchor="w", justify="left")
        self.detail_title.pack(fill="x", padx=14)
        self.detail_meta = tk.Label(detail_card, text="Choose a row from the history table.",
                                  bg=PANEL_BG, fg=MUTED, font=font(9), anchor="w",
                                  justify="left")
        self.detail_meta.pack(fill="x", padx=14, pady=(8, 8))
        self.detail_reason = tk.Label(detail_card, text="", bg=PANEL_BG, fg=FAINT,
                                    font=font(9), anchor="w", justify="left")
        self.detail_reason.pack(fill="x", padx=14)
        self.detail_ocr = tk.Label(detail_card, text="", bg=PANEL_BG, fg=MUTED,
                                 font=font(9), anchor="w", justify="left")
        self.detail_ocr.pack(fill="x", padx=14, pady=(6, 6))
        tk.Label(detail_card, text="OCR PREVIEW", bg=PANEL_BG, fg=FAINT, font=font(8, "bold"),
                anchor="w").pack(fill="x", padx=14, pady=(6, 2))
        self.preview = tk.Text(detail_card, height=10, bg="#0a1422", fg=TEXT,
                             insertbackground=TEXT, relief="flat", bd=0, wrap="word",
                             font=font(9), highlightthickness=1, highlightbackground=BORDER)
        self.preview.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        self.preview.configure(state="disabled")
        self.actions = tk.Frame(detail_card, bg=PANEL_BG)
        self.actions.pack(fill="x", padx=14, pady=(0, 14))
        self.btn_study = tk.Button(self.actions, text="Mark as study", command=lambda: self.mark_correction("study"),
                                 bg="#052e16", fg=GREEN, activebackground="#166534",
                                 activeforeground=GREEN, font=font(9, "bold"), relief="flat",
                                 bd=0, padx=10, pady=7, cursor="hand2")
        self.btn_study.pack(side="left", expand=True, padx=(0, 4))
        self.btn_not = tk.Button(self.actions, text="Mark as not study", command=lambda: self.mark_correction("not-study"),
                              bg="#241116", fg=RED, activebackground="#450a0a",
                              activeforeground=RED, font=font(9, "bold"), relief="flat",
                              bd=0, padx=10, pady=7, cursor="hand2")
        self.btn_not.pack(side="left", expand=True, padx=(4, 0))
        self.btn_clear = tk.Button(self.actions, text="Clear correction", command=self.clear_correction,
                                 bg=PANEL_BG_2, fg=MUTED, activebackground=BORDER,
                                 activeforeground=TEXT, font=font(9, "bold"), relief="flat",
                                 bd=0, padx=10, pady=7, cursor="hand2")
        self.btn_clear.pack(side="left", padx=(8, 0))

        self.activity_rows: list[dict] = []
        self.selected_row: Optional[dict] = None

    def reload(self) -> None:
        self.app.load_data()
        self.refresh_table()

    def refresh(self) -> None:
        self.refresh_table()

    def refresh_table(self) -> None:
        query = self.search_var.get().strip().lower()
        filter_text = self.filter_var.get()
        self.tree.delete(*self.tree.get_children())
        self.activity_rows = []
        for row in reversed(self.app.rows):
            label = effective_label(row)
            if filter_text == "Study" and label not in {"Study", "Manual"}:
                continue
            if filter_text == "Manual" and label != "Manual":
                continue
            if filter_text == "Non-study" and label != "Non-study":
                continue
            if filter_text == "Paused" and label != "Paused":
                continue
            if filter_text == "Unknown" and label != "Unknown":
                continue
            if filter_text == "Corrected" and not row.get("_corrected"):
                continue
            haystack = " ".join([
                str(row.get("process", "")), str(row.get("window_title", "")),
                str(row.get("reason", "")), str(row.get("ocr_status", "")), label.lower(),
            ]).lower()
            if query and query not in haystack:
                continue
            self.activity_rows.append(row)
            values = (
                format_row_time(row["_ts"]).replace("\n", " "),
                (row.get("process") or "unknown")[:28],
                (row.get("window_title") or "(no window title)")[:70],
                label,
                (row.get("_reason") or row.get("reason") or "")[:80],
                (row.get("ocr_status") or "unknown")[:24],
            )
            tags = (label.lower(),)
            if row.get("_corrected"):
                tags = ("corrected",)
            self.tree.insert("", "end", values=values, tags=tags)
        self.status_label.configure(text=f"{len(self.activity_rows)} shown")
        if self.activity_rows:
            first = self.tree.get_children()[0]
            self.tree.selection_set(first)
            self.tree.see(first)
            self.selected_row = self.activity_rows[0]
            self.show_detail(self.selected_row)

    def _on_select(self, _event=None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        index = self.tree.index(selection[0])
        if 0 <= index < len(self.activity_rows):
            self.selected_row = self.activity_rows[index]
            self.show_detail(self.selected_row)

    def show_detail(self, row: dict) -> None:
        label = effective_label(row)
        color = STATUS_COLORS.get(label, MUTED)
        self.detail_title.configure(text=row.get("process") or "unknown", fg=TEXT)
        ts = row["_ts"].strftime("%d %b %Y, %H:%M:%S")
        title = row.get("window_title") or "(no window title)"
        self.detail_meta.configure(
            text=f"Time: {ts}\nWindow: {title}\nClassification: {label}"
        )
        self.detail_reason.configure(text=f"Reason: {row.get('_reason') or row.get('reason') or '—'}")
        self.detail_ocr.configure(
            text=f"OCR: {row.get('ocr_status') or 'unknown'}  •  Confidence: {row.get('_confidence', 0):.0%}"
        )
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", row.get("ocr_preview") or "No OCR preview captured.")
        self.preview.configure(state="disabled")
        self.detail_title.configure(fg=color)

    def mark_correction(self, corrected: str) -> None:
        if not self.selected_row:
            self.status_label.configure(text="Select a row first")
            return
        row = self.selected_row
        append_correction(row["timestamp"], row.get("process") or "",
                        row.get("_status") or "", corrected, "corrected from UI")
        self.app.load_data()
        self.refresh_table()
        self.status_label.configure(text="Correction saved")

    def clear_correction(self) -> None:
        if not self.selected_row:
            self.status_label.configure(text="Select a row first")
            return
        row = self.selected_row
        remove_correction(row["timestamp"], row.get("process") or "")
        self.app.load_data()
        self.refresh_table()
        self.status_label.configure(text="Correction cleared")

    def export_visible(self) -> None:
        try:
            EXPORT_DIR.mkdir(parents=True, exist_ok=True)
            path = EXPORT_DIR / f"activity_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
            fields = ["timestamp", "process", "window_title", "classification", "reason",
                     "confidence", "ocr_status", "ocr_preview"]
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                for row in self.activity_rows:
                    writer.writerow({
                        "timestamp": row["_ts"].isoformat(timespec="seconds"),
                        "process": row.get("process", ""),
                        "window_title": row.get("window_title", ""),
                        "classification": effective_label(row),
                        "reason": row.get("_reason") or row.get("reason", ""),
                        "confidence": row.get("_confidence", 0),
                        "ocr_status": row.get("ocr_status", ""),
                        "ocr_preview": row.get("ocr_preview", ""),
                    })
            self.status_label.configure(text=f"Exported: {path.name}")
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc))


class SettingsPage(Page):
    def __init__(self, app: "StudyMonitorApp"):
        super().__init__(app.content, app, "Settings", "Tuning, appearance and startup behaviour.")
        self.app = app
        self.vars: dict[str, tk.Variable] = {}
        self.texts: dict[str, tk.Text] = {}
        self.scroller = ScrollableFrame(self.body, bg=APP_BG)
        self.scroller.pack(fill="both", expand=True)
        inner = self.scroller.inner

        tk.Label(inner, text="CHANGES SAVE TO config.json AUTOMATICALLY WHEN YOU PRESS SAVE.",
                 bg=APP_BG, fg=FAINT, font=font(8, "bold"), anchor="w").pack(fill="x", pady=(0, 8))

        def group(title: str, subtitle: str = "") -> tk.Frame:
            card = Card(inner)
            card.pack(fill="x", pady=7)
            head = tk.Frame(card, bg=PANEL_BG)
            head.pack(fill="x", padx=14, pady=(12, 2))
            tk.Label(head, text=title.upper(), bg=PANEL_BG, fg=TEXT,
                    font=font(10, "bold"), anchor="w").pack(side="left")
            if subtitle:
                tk.Label(head, text=subtitle, bg=PANEL_BG, fg=FAINT,
                        font=font(8), anchor="e").pack(side="right")
            body = tk.Frame(card, bg=PANEL_BG)
            body.pack(fill="x", padx=14, pady=(8, 14))
            return body

        def entry_row(body: tk.Frame, key: str, label: str, value: str,
                    width: int = 16, hint: str = "") -> None:
            row = tk.Frame(body, bg=PANEL_BG)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=label, bg=PANEL_BG, fg=MUTED, font=font(9),
                    width=24, anchor="w").pack(side="left")
            var = tk.StringVar(value=str(value))
            self.vars[key] = var
            make_entry(row, var, width).pack(side="left", padx=(8, 8))
            if hint:
                tk.Label(row, text=hint, bg=PANEL_BG, fg=FAINT, font=font(8)).pack(side="left")

        def check_row(body: tk.Frame, key: str, label: str, value: bool,
                    description: str = "") -> None:
            var = tk.BooleanVar(value=bool(value))
            self.vars[key] = var
            make_check(body, label, var, description)

        def text_row(body: tk.Frame, key: str, label: str, value: str,
                   height: int = 4) -> None:
            tk.Label(body, text=label, bg=PANEL_BG, fg=MUTED, font=font(9),
                    anchor="w").pack(fill="x", pady=(6, 2))
            var = tk.StringVar(value=value)
            text = make_text(body, var, height=height)
            text.pack(fill="x")
            self.texts[key] = text

        monitoring = group("Monitoring", "How often the screen is inspected")
        entry_row(monitoring, "signal_interval_sec", "Signal check (seconds)",
                 self.app.cfg.get("signal_interval_sec", 3), 8, "Fast window/title scan")
        entry_row(monitoring, "log_interval_sec", "Log interval (seconds)",
                 self.app.cfg.get("log_interval_sec", 60), 8, "CSV history cadence")
        entry_row(monitoring, "ocr_interval_sec", "OCR interval (seconds)",
                 self.app.cfg.get("ocr_interval_sec", 300), 8, "Page text extraction")
        check_row(monitoring, "camera_enabled", "Camera / face check",
                 bool(self.app.cfg.get("camera_enabled", False)),
                 "Requires an attached camera; off by default.")
        check_row(monitoring, "phone_detection_enabled", "Phone / screen check",
                 bool(self.app.cfg.get("phone_detection_enabled", False)),
                 "Optional local phone-screen detection.")
        check_row(monitoring, "ocr_enabled", "Screen OCR",
                 bool(self.app.cfg.get("ocr_enabled", True)),
                 "Reads text from the active window to classify activity.")
        check_row(monitoring, "log_window_title", "Log window titles",
                 bool(self.app.cfg.get("log_window_title", False)),
                 "Private: window titles can contain document or message names.")

        goals = group("Daily study goals", "Targets and session lengths")
        entry_row(goals, "goal_hours", "Daily goal (hours)",
                 self.app.cfg.get("daily_goal_min", 360) / 60.0, 8, "e.g. 6")
        entry_row(goals, "study_minutes", "Study session (minutes)",
                 self.app.cfg.get("study_minutes", 25), 8, "Focus / work session")
        entry_row(goals, "break_minutes", "Break (minutes)",
                 self.app.cfg.get("break_minutes", 10), 8, "Automatic break length")
        entry_row(goals, "snooze_minutes", "Snooze (minutes)",
                 self.app.cfg.get("snooze_minutes", 10), 8, "Reminder snooze")
        entry_row(goals, "repeat_min", "Reminder repeat (minutes)",
                 self.app.cfg.get("repeat_min", 15), 8, "0 disables reminders")

        reminders = group("Reminders", "Spoken prompts and timing")
        row = tk.Frame(reminders, bg=PANEL_BG)
        row.pack(fill="x", pady=3)
        tk.Label(row, text="Reminder text", bg=PANEL_BG, fg=MUTED, font=font(9),
                width=24, anchor="w").pack(side="left")
        self.vars["reminder_text"] = tk.StringVar(
            value=self.app.cfg.get("reminder_text", "Time for a quick focus check.")
        )
        make_entry(row, self.vars["reminder_text"], 46).pack(side="left", padx=(8, 0))
        check_row(reminders, "reminders_enabled", "Enable spoken reminders",
                 bool(int(self.app.cfg.get("repeat_min", 15)) > 0),
                 "When off, repeat minutes are saved as 0.")
        entry_row(reminders, "grace_sec", "Grace period (seconds)",
                 self.app.cfg.get("grace_sec", 2), 8, "Ignore brief app switches")

        ocr = group("OCR settings", "Local Windows text extraction")
        check_row(ocr, "ocr_enabled_again", "OCR enabled",
                 bool(self.app.cfg.get("ocr_enabled", True)), "")
        entry_row(ocr, "ocr_preview_chars", "Preview characters",
                 self.app.cfg.get("ocr_preview_chars", 300), 8, "Stored in activity history")
        entry_row(ocr, "ocr_timeout_sec", "OCR timeout (seconds)",
                 self.app.cfg.get("ocr_timeout_sec", 15), 8, "Keeps monitoring responsive")
        tk.Label(ocr, text=f"Engine: Windows.Media.Ocr  •  Current status: "
                 f"{self.app.state.get('ocr_status') or 'unknown'}",
                 bg=PANEL_BG, fg=FAINT, font=font(8), anchor="w").pack(fill="x", pady=(8, 0))

        rules = group("Application classification rules", "Processes and title keywords")
        text_row(rules, "study_processes", "Study processes (one per line)",
                 "\n".join(self.app.cfg.get("study_processes", [])[:80]), 6)
        text_row(rules, "nonstudy_processes", "Non-study processes",
                 "\n".join(self.app.cfg.get("nonstudy_processes", [])[:80]), 6)
        text_row(rules, "excluded_processes", "Excluded applications (never monitored)",
                 "\n".join(self.app.cfg.get("excluded_processes", [])[:80]), 5)
        text_row(rules, "browser_processes", "Browser processes",
                 "\n".join(self.app.cfg.get("browser_processes", [])[:80]), 5)
        text_row(rules, "study_keywords", "Study title keywords",
                 "\n".join(self.app.cfg.get("study_title_keywords", [])[:120]), 5)
        text_row(rules, "nonstudy_keywords", "Non-study title keywords",
                 "\n".join(self.app.cfg.get("nonstudy_title_keywords", [])[:120]), 5)

        appearance = group("Appearance and floating widget", "Dark UI and small status pill")
        row = tk.Frame(appearance, bg=PANEL_BG)
        row.pack(fill="x", pady=3)
        tk.Label(row, text="Accent colour", bg=PANEL_BG, fg=MUTED, font=font(9),
                width=24, anchor="w").pack(side="left")
        self.vars["accent_color"] = tk.StringVar(value=self.app.cfg.get("accent_color", ACCENT))
        ttk.Combobox(row, textvariable=self.vars["accent_color"], width=18, state="readonly",
                    values=["#6366f1", "#10b981", "#f59e0b", "#38bdf8", "#a78bfa"]
                    ).pack(side="left", padx=(8, 0))
        check_row(appearance, "always_on_top", "Always on top",
                 bool(self.app.cfg.get("always_on_top", True)), "")
        check_row(appearance, "floating_pill", "Show floating status pill",
                 bool(self.app.cfg.get("floating_pill", False)),
                 "A small draggable status pill above the taskbar.")
        row = tk.Frame(appearance, bg=PANEL_BG)
        row.pack(fill="x", pady=3)
        tk.Label(row, text="Opacity", bg=PANEL_BG, fg=MUTED, font=font(9),
                width=24, anchor="w").pack(side="left")
        self.vars["opacity"] = tk.IntVar(value=int(float(self.app.cfg.get("opacity", 0.98)) * 100))
        tk.Scale(row, variable=self.vars["opacity"], from_=70, to=100, orient="horizontal",
                bg=PANEL_BG, fg=MUTED, highlightthickness=0, troughcolor=BORDER,
                activebackground=ACCENT, bd=0, showvalue=False, length=180).pack(side="left", padx=(8, 0))

        startup = group("Startup behaviour", "Launch at Windows login")
        check_row(startup, "launch_at_login", "Launch Study Monitor at login",
                 startup_enabled(), "Uses the hidden launcher in the Startup folder.")
        row = tk.Frame(startup, bg=PANEL_BG)
        row.pack(fill="x", pady=(6, 0))
        tk.Button(row, text="Open Startup folder", command=self.open_startup_folder,
                 bg=PANEL_BG_2, fg=MUTED, activebackground=BORDER, activeforeground=TEXT,
                 font=font(9), relief="flat", bd=0, padx=10, pady=6, cursor="hand2").pack(side="left")
        tk.Label(row, text=str(STARTUP_VBS), bg=PANEL_BG, fg=FAINT, font=font(8),
                anchor="w").pack(side="left", padx=(8, 0))

        footer = tk.Frame(self.body, bg=APP_BG)
        footer.pack(fill="x", pady=(10, 0))
        self.save_button = tk.Button(footer, text="Save settings", command=self.save,
                                  bg=ACCENT, fg="white", activebackground=ACCENT_2,
                                  activeforeground="white", font=font(10, "bold"),
                                  relief="flat", bd=0, padx=18, pady=9, cursor="hand2")
        self.save_button.pack(side="right")
        self.save_status = tk.Label(footer, text="", bg=APP_BG, fg=FAINT, font=font(9))
        self.save_status.pack(side="left", pady=8)

    def open_startup_folder(self) -> None:
        try:
            STARTUP_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(STARTUP_DIR)
        except Exception as exc:
            messagebox.showerror("Startup folder", str(exc))

    def _parse_list(self, text: str) -> list[str]:
        items = []
        for part in text.replace("\n", ",").split(","):
            value = part.strip().lower()
            if value:
                items.append(value)
        return items

    def save(self) -> None:
        cfg = self.app.cfg
        try:
            cfg["signal_interval_sec"] = max(1, int(float(self.vars["signal_interval_sec"].get())))
            cfg["log_interval_sec"] = max(1, int(float(self.vars["log_interval_sec"].get())))
            cfg["ocr_interval_sec"] = max(1, int(float(self.vars["ocr_interval_sec"].get())))
            cfg["daily_goal_min"] = max(1, int(float(self.vars["goal_hours"].get()) * 60))
            cfg["study_minutes"] = max(1, int(float(self.vars["study_minutes"].get())))
            cfg["break_minutes"] = max(0, int(float(self.vars["break_minutes"].get())))
            cfg["snooze_minutes"] = max(0, int(float(self.vars["snooze_minutes"].get())))
            cfg["repeat_min"] = 0 if not self.vars["reminders_enabled"].get() else max(
                0, int(float(self.vars["repeat_min"].get()))
            )
            cfg["grace_sec"] = max(0, int(float(self.vars["grace_sec"].get())))
            cfg["reminder_text"] = self.vars["reminder_text"].get().strip()
            cfg["ocr_preview_chars"] = max(0, int(float(self.vars["ocr_preview_chars"].get())))
            cfg["ocr_timeout_sec"] = max(1, int(float(self.vars["ocr_timeout_sec"].get())))
            cfg["camera_enabled"] = bool(self.vars["camera_enabled"].get())
            cfg["phone_detection_enabled"] = bool(self.vars["phone_detection_enabled"].get())
            cfg["ocr_enabled"] = bool(self.vars["ocr_enabled"].get() or self.vars["ocr_enabled_again"].get())
            cfg["log_window_title"] = bool(self.vars["log_window_title"].get())
            cfg["study_processes"] = self._parse_list(self.texts["study_processes"].get("1.0", "end-1c"))
            cfg["nonstudy_processes"] = self._parse_list(self.texts["nonstudy_processes"].get("1.0", "end-1c"))
            cfg["excluded_processes"] = self._parse_list(self.texts["excluded_processes"].get("1.0", "end-1c"))
            cfg["browser_processes"] = self._parse_list(self.texts["browser_processes"].get("1.0", "end-1c"))
            cfg["study_title_keywords"] = self._parse_list(self.texts["study_keywords"].get("1.0", "end-1c"))
            cfg["nonstudy_title_keywords"] = self._parse_list(self.texts["nonstudy_keywords"].get("1.0", "end-1c"))
            cfg["accent_color"] = self.vars["accent_color"].get()
            cfg["always_on_top"] = bool(self.vars["always_on_top"].get())
            cfg["opacity"] = max(0.7, min(1.0, self.vars["opacity"].get() / 100))
            cfg["floating_pill"] = bool(self.vars["floating_pill"].get())
            cfg["launch_at_login"] = bool(self.vars["launch_at_login"].get())
            cfg["check_interval_sec"] = cfg["ocr_interval_sec"]
            with (BASE / "config.json").open("w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
            self.app.apply_appearance()
            sync_startup(cfg["launch_at_login"])
            self.save_status.configure(text="Settings saved", fg=GREEN)
        except Exception as exc:
            self.save_status.configure(text=f"Save failed: {exc}", fg=RED)

    def refresh(self) -> None:
        pass


class PrivacyPage(Page):
    def __init__(self, app: "StudyMonitorApp"):
        super().__init__(app.content, app, "Privacy Centre", "Local by design: what is read, stored and deleted.")
        self.scroller = ScrollableFrame(self.body, bg=APP_BG)
        self.scroller.pack(fill="both", expand=True)
        inner = self.scroller.inner

        def card(title: str, subtitle: str = "") -> tk.Frame:
            wrap = Card(inner)
            wrap.pack(fill="x", pady=7)
            head = tk.Frame(wrap, bg=PANEL_BG)
            head.pack(fill="x", padx=14, pady=(12, 2))
            tk.Label(head, text=title.upper(), bg=PANEL_BG, fg=TEXT,
                    font=font(10, "bold"), anchor="w").pack(side="left")
            if subtitle:
                tk.Label(head, text=subtitle, bg=PANEL_BG, fg=FAINT,
                        font=font(8), anchor="e").pack(side="right")
            body = tk.Frame(wrap, bg=PANEL_BG)
            body.pack(fill="x", padx=14, pady=(8, 14))
            return body

        captured = card("What we capture", "Only what is needed to classify the active window")
        rows = [
            ("Active window", "Process name, executable path and window title (if title logging is enabled)."),
            ("Screen text", "English OCR text from the active window, limited to the configured preview length."),
            ("Timestamps", "Time, classification, detection reason, confidence and cumulative study seconds."),
            ("Camera / phone", "Optional liveness or phone-screen detection, if explicitly enabled."),
            ("Study state", "Current pause, snooze and manual-override timers used by the monitor."),
        ]
        for label, text in rows:
            row = tk.Frame(captured, bg=PANEL_BG)
            row.pack(fill="x", pady=2)
            tk.Label(row, text=label, bg=PANEL_BG, fg=FAINT, font=font(8),
                    width=18, anchor="w").pack(side="left")
            tk.Label(row, text=text, bg=PANEL_BG, fg=MUTED, font=font(9),
                    anchor="w", justify="left").pack(side="left", fill="x", expand=True)

        not_captured = card("What we do not capture", "No keystrokes, clipboard or cloud upload")
        for text in (
            "Keystrokes, passwords and clipboard contents are never read.",
            "Audio recordings and microphone content are not collected.",
            "Screenshots are not saved; OCR images are temporary and deleted after processing.",
            "There is no automatic upload to an external AI or analytics service.",
        ):
            tk.Label(not_captured, text="•  " + text, bg=PANEL_BG, fg=MUTED,
                    font=font(9), anchor="w", justify="left").pack(fill="x", pady=2)

        ocr = card("OCR processing", "Windows native OCR, local and temporary")
        self.ocr_status_label = tk.Label(ocr, text="", bg=PANEL_BG, fg=MUTED,
                                       font=font(9), anchor="w", justify="left")
        self.ocr_status_label.pack(fill="x", pady=2)
        tk.Label(ocr, text="Images: written to the temp folder, read by ocr_engine.ps1, then deleted.",
                bg=PANEL_BG, fg=FAINT, font=font(8), anchor="w", justify="left").pack(fill="x", pady=(4, 0))

        excluded = card("Excluded applications", "Never classified or OCR'd")
        self.excluded_label = tk.Label(excluded, text="", bg=PANEL_BG, fg=MUTED,
                                     font=font(9), anchor="w", justify="left")
        self.excluded_label.pack(fill="x", pady=2)

        locations = card("Data locations and retention", "Logs stay on this machine until you delete them")
        self.locations_label = tk.Label(locations, text="", bg=PANEL_BG, fg=MUTED,
                                      font=font(9), anchor="w", justify="left")
        self.locations_label.pack(fill="x", pady=2)
        tk.Label(locations, text="Retention: no automatic expiry. Delete today's data, export a copy, or clear the log from here.",
                bg=PANEL_BG, fg=FAINT, font=font(8), anchor="w", justify="left").pack(fill="x", pady=(6, 0))

        flow = card("How data flows", "A short, local path")
        for i, text in enumerate(
            ("Active window → local window capture → Windows OCR → local keyword/classifier → log and state → optional spoken reminder.",
             "Camera or phone detection, if enabled, is evaluated locally and is not saved as an image."),
            start=1,
        ):
            tk.Label(flow, text=f"{i}.  {text}", bg=PANEL_BG, fg=MUTED, font=font(9),
                    anchor="w", justify="left").pack(fill="x", pady=3)

        controls = card("Your controls", "Stop, export or delete without losing the app")
        buttons = tk.Frame(controls, bg=PANEL_BG)
        buttons.pack(fill="x", pady=(2, 6))
        tk.Button(buttons, text="Open log folder", command=self.app.open_log_folder,
                 bg=PANEL_BG_2, fg=TEXT, activebackground=BORDER, activeforeground=TEXT,
                 font=font(9), relief="flat", bd=0, padx=12, pady=7, cursor="hand2").pack(side="left", padx=(0, 6))
        tk.Button(buttons, text="Export activity CSV", command=self.app.export_activity,
                 bg="#0d2333", fg=BLUE, activebackground="#123147", activeforeground=BLUE,
                 font=font(9), relief="flat", bd=0, padx=12, pady=7, cursor="hand2").pack(side="left", padx=6)
        tk.Button(buttons, text="Delete today's data", command=self.app.delete_today_data,
                 bg="#241116", fg=RED, activebackground="#450a0a", activeforeground=RED,
                 font=font(9), relief="flat", bd=0, padx=12, pady=7, cursor="hand2").pack(side="left", padx=6)
        tk.Button(buttons, text="Stop monitoring", command=self.app.stop_monitoring,
                 bg=PANEL_BG_2, fg=MUTED, activebackground=BORDER, activeforeground=TEXT,
                 font=font(9), relief="flat", bd=0, padx=12, pady=7, cursor="hand2").pack(side="left", padx=6)
        tk.Label(controls, text="Stopping stops the background monitor and closes this window. "
                "You can relaunch from the Start Menu or Startup folder.",
                bg=PANEL_BG, fg=FAINT, font=font(8), anchor="w", justify="left").pack(fill="x")

        self.refresh()

    def refresh(self) -> None:
        state = self.app.state
        cfg = self.app.cfg
        last_ocr = state.get("last_ocr_check")
        try:
            last_ocr_text = dt.datetime.fromtimestamp(float(last_ocr)).strftime("%d %b %Y, %H:%M:%S")
        except Exception:
            last_ocr_text = str(last_ocr or "—")
        self.ocr_status_label.configure(
            text=f"Enabled: {'Yes' if cfg.get('ocr_enabled') else 'No'}  •  "
                 f"Status: {state.get('ocr_status') or 'unknown'}  •  "
                 f"Last OCR: {last_ocr_text}"
        )
        excluded = cfg.get("excluded_processes", []) or []
        self.excluded_label.configure(text="\n".join(excluded) if excluded else "No exclusions configured.")
        sizes = []
        for path in (LOG_PATH, STATE_PATH, CORRECTIONS_PATH):
            try:
                sizes.append(f"{path.name}: {path.stat().st_size / 1024:.1f} KB")
            except Exception:
                sizes.append(f"{path.name}: missing")
        self.locations_label.configure(
            text="\n".join([
                f"History: {LOG_PATH}",
                f"State: {STATE_PATH}",
                f"Corrections: {CORRECTIONS_PATH}",
                f"Exports: {EXPORT_DIR}",
                "Sizes: " + "  •  ".join(sizes),
            ])
        )


class FloatingPill:
    def __init__(self, app: "StudyMonitorApp"):
        self.app = app
        self.win = tk.Toplevel(app)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=PANEL_BG, highlightbackground=BORDER, highlightthickness=1)
        self.win.geometry("244x44")
        self.dot = tk.Frame(self.win, bg=GREEN, width=7, height=7)
        self.dot.pack(side="left", padx=(10, 7))
        self.label = tk.Label(self.win, text="Studying", bg=PANEL_BG, fg=TEXT,
                            font=font(9, "bold"), padx=(0, 12))
        self.label.pack(side="left", fill="x", expand=True)
        for widget in (self.win, self.dot, self.label):
            widget.bind("<Button-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)
            widget.bind("<Button-1>", self._click, add="+")

    def _drag_start(self, event) -> None:
        self._dx = event.x
        self._dy = event.y

    def _drag_move(self, event) -> None:
        self.win.geometry(f"+{event.x_root - self._dx}+{event.y_root - self._dy}")

    def _click(self, _event=None) -> None:
        self.app.deiconify()
        self.app.lift()
        self.app.attributes("-topmost", True)

    def update(self) -> None:
        state = self.app.state
        now = time.time()
        paused = now < float(state.get("paused_until", 0))
        manual = now < float(state.get("manual_study_until", 0))
        snoozed = now < float(state.get("snooze_until", 0))
        if paused:
            text, color = "Paused", BLUE
        elif manual:
            text, color = "Manual study", PURPLE
        elif snoozed:
            text, color = "Snoozed", AMBER
        elif state.get("last_status") is True:
            text, color = "Studying", GREEN
        elif state.get("last_status") is False:
            text, color = "Not studying", RED
        else:
            text, color = "Idle", MUTED
        self.dot.configure(bg=color)
        self.label.configure(text=f" {text} ")

    def destroy(self) -> None:
        try:
            self.win.destroy()
        except Exception:
            pass


class ScrollableFrame(tk.Frame):
    def __init__(self, master, bg: str = PANEL_BG):
        super().__init__(master, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.inner.bind(
            "<Configure>",
            lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(self.window, width=e.width),
        )

        def wheel(_event, direction):
            self.canvas.yview_scroll(direction, "units")

        self.canvas.bind("<MouseWheel>", lambda e: wheel(e, -1 if e.delta > 0 else 1))
        self.canvas.bind("<Button-4>", lambda e: wheel(e, -1))
        self.canvas.bind("<Button-5>", lambda e: wheel(e, 1))


class StudyMonitorApp(tk.Tk):
    NAV = [
        ("overview", "Overview", "◍"),
        ("analytics", "Analytics", "▤"),
        ("activity", "Activity History", "☰"),
        ("settings", "Settings", "⚙"),
        ("privacy", "Privacy Centre", "🔒"),
    ]

    def __init__(self, state: dict, cfg: dict, speaker, stop_event):
        super().__init__()
        self.state = state
        self.cfg = cfg
        self.speaker = speaker
        self.stop_event = stop_event
        self.rows: list[dict] = []
        self.analysis: dict = {}
        self.log_mtime = 0.0
        self.floating: Optional[FloatingPill] = None
        self.nav_items: dict[str, NavItem] = {}
        self.current_page = "overview"

        self.title("Study Monitor")
        self.geometry("1280x820+80+40")
        self.minsize(1120, 760)
        self.configure(bg=APP_BG)
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        self.style = ttk.Style(self)
        try:
            self.style.theme_use("clam")
        except Exception:
            pass
        self.style.configure("Dark.Treeview", background=PANEL_BG_2,
                          fieldbackground=PANEL_BG_2, foreground=TEXT,
                          rowheight=28, borderwidth=0, font=font(9))
        self.style.map("Dark.Treeview",
                     background=[("selected", "#1e293b")],
                     foreground=[("selected", TEXT)])
        self.style.configure("Dark.Treeview.Heading", background="#0b1220",
                          foreground=MUTED, font=font(8, "bold"), relief="flat")
        self.style.map("Dark.Treeview.Heading",
                     background=[("active", "#111c2e")])

        self.build_sidebar()
        self.build_pages()
        self.load_data()
        self.protocol("WM_DELETE_WINDOW", self.stop_monitoring)
        self.apply_appearance()
        self.after(1000, self.tick)
        for index, (key, _label, _icon) in enumerate(self.NAV, start=1):
            self.bind_all(f"<Control-{index}>", lambda _e, k=key: self.show_page(k))
            self.bind_all(f"<Control-Key-{index}>", lambda _e, k=key: self.show_page(k))

    def build_sidebar(self) -> None:
        sidebar = tk.Frame(self, bg=SIDE_BG, width=238)
        sidebar.grid(row=0, column=0, sticky="nsw")
        sidebar.pack_propagate(False)
        sidebar.grid_propagate(False)

        logo = tk.Frame(sidebar, bg=SIDE_BG)
        logo.pack(fill="x", padx=20, pady=(22, 14))
        canvas = tk.Canvas(logo, width=40, height=40, bg=SIDE_BG, highlightthickness=0)
        canvas.create_rectangle(0, 0, 40, 40, fill=ACCENT, outline="")
        canvas.create_text(20, 21, text="S", fill="white", font=font(17, "bold"))
        canvas.pack(side="left")
        words = tk.Frame(logo, bg=SIDE_BG)
        words.pack(side="left", padx=(10, 0))
        tk.Label(words, text="STUDY MONITOR", bg=SIDE_BG, fg=TEXT,
                font=font(10, "bold"), anchor="w").pack(fill="x")
        tk.Label(words, text="Focus workspace", bg=SIDE_BG, fg=FAINT,
                font=font(8), anchor="w").pack(fill="x")

        nav = tk.Frame(sidebar, bg=SIDE_BG)
        nav.pack(fill="x", padx=12, pady=(10, 10))
        for key, label, icon in self.NAV:
            item = NavItem(nav, self, key, label, icon)
            item.pack(fill="x")
            self.nav_items[key] = item

        bottom = tk.Frame(sidebar, bg=SIDE_BG)
        bottom.pack(side="bottom", fill="x", padx=16, pady=16)
        status_card = tk.Frame(bottom, bg=PANEL_BG, highlightbackground=BORDER,
                            highlightthickness=1)
        status_card.pack(fill="x", pady=(0, 8))
        dot = tk.Frame(status_card, bg=GREEN, width=8, height=8)
        dot.pack(side="left", padx=(10, 8), pady=10)
        self.monitor_dot = dot
        text_box = tk.Frame(status_card, bg=PANEL_BG)
        text_box.pack(side="left", fill="x", expand=True, pady=8)
        self.monitor_label = tk.Label(text_box, text="Monitor running", bg=PANEL_BG,
                                    fg=TEXT, font=font(9, "bold"), anchor="w")
        self.monitor_label.pack(fill="x")
        self.last_check_label = tk.Label(text_box, text="Last check: —", bg=PANEL_BG,
                                       fg=FAINT, font=font(8), anchor="w")
        self.last_check_label.pack(fill="x")

        actions = tk.Frame(bottom, bg=SIDE_BG)
        actions.pack(fill="x")
        tk.Button(actions, text="Open log", command=self.open_log_folder,
                 bg=PANEL_BG_2, fg=MUTED, activebackground=BORDER,
                 activeforeground=TEXT, font=font(9), relief="flat", bd=0,
                 padx=10, pady=7, cursor="hand2").pack(side="left", expand=True, fill="x")
        tk.Button(actions, text="Quit", command=self.stop_monitoring,
                 bg=PANEL_BG_2, fg=FAINT, activebackground=BORDER,
                 activeforeground=TEXT, font=font(9), relief="flat", bd=0,
                 padx=10, pady=7, cursor="hand2").pack(side="left", padx=(6, 0), expand=True, fill="x")

    def build_pages(self) -> None:
        self.content = tk.Frame(self, bg=APP_BG)
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)
        self.pages: dict[str, Page] = {}
        for key, cls in (
            ("overview", OverviewPage),
            ("analytics", AnalyticsPage),
            ("activity", ActivityPage),
            ("settings", SettingsPage),
            ("privacy", PrivacyPage),
        ):
            page = cls(self)
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[key] = page
        self.pages["overview"].tkraise()

    def show_page(self, key: str) -> None:
        print(f"show_page: {key}", flush=True)
        self.current_page = key
        page = self.pages.get(key)
        if page is not None:
            page.tkraise()
            page.refresh()
        for nav_key, item in self.nav_items.items():
            item.set_active(nav_key == key)

    def load_data(self) -> None:
        self.rows = load_log_rows()
        self.analysis = build_analysis(self.rows, int(self.cfg.get("daily_goal_min", 360)))
        try:
            self.log_mtime = LOG_PATH.stat().st_mtime
        except Exception:
            self.log_mtime = 0.0

    def tick(self) -> None:
        try:
            mtime = LOG_PATH.stat().st_mtime if LOG_PATH.exists() else 0.0
            if mtime != self.log_mtime:
                self.load_data()
            page = self.pages.get(self.current_page)
            if page is not None:
                page.refresh()
            now = time.time()
            paused = now < float(self.state.get("paused_until", 0))
            manual = now < float(self.state.get("manual_study_until", 0))
            snoozed = now < float(self.state.get("snooze_until", 0))
            if paused:
                label, color = "Paused", BLUE
            elif manual:
                label, color = "Manual study", PURPLE
            elif snoozed:
                label, color = "Snoozed", AMBER
            elif self.state.get("last_status") is True:
                label, color = "Monitoring", GREEN
            elif self.state.get("last_status") is False:
                label, color = "Not studying", RED
            else:
                label, color = "Idle", MUTED
            self.monitor_label.configure(text=label, fg=color)
            self.monitor_dot.configure(bg=color)
            last = float(self.state.get("last_check") or 0)
            self.last_check_label.configure(
                text=f"Last check: {dt.datetime.fromtimestamp(last).strftime('%H:%M:%S')}"
                if last else "Last check: —"
            )
            if self.floating is not None:
                self.floating.update()
        except Exception as exc:
            print(f"UI tick error: {exc}", file=__import__("sys").stderr)
        self.after(1000, self.tick)

    def apply_appearance(self) -> None:
        try:
            self.attributes("-topmost", bool(self.cfg.get("always_on_top", True)))
            self.attributes("-alpha", max(0.7, min(1.0, float(self.cfg.get("opacity", 0.98)))))
        except Exception:
            pass
        color = self.cfg.get("accent_color", ACCENT)
        for item in self.nav_items.values():
            active = item._active
            item.indicator.configure(bg=color if active else SIDE_BG)
            item.dot.configure(bg=color if active else SIDE_BG)
            item.icon_label.configure(fg=color if active else MUTED)
        if self.cfg.get("floating_pill"):
            if self.floating is None:
                self.floating = FloatingPill(self)
            self.floating.update()
        elif self.floating is not None:
            self.floating.destroy()
            self.floating = None

    def open_log_folder(self) -> None:
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(LOG_DIR)
        except Exception as exc:
            messagebox.showerror("Log folder", str(exc))

    def export_activity(self) -> None:
        try:
            EXPORT_DIR.mkdir(parents=True, exist_ok=True)
            path = EXPORT_DIR / f"activity_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"
            fields = ["timestamp", "process", "window_title", "classification", "reason",
                     "confidence", "ocr_status", "ocr_preview"]
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                for row in self.rows:
                    writer.writerow({
                        "timestamp": row["_ts"].isoformat(timespec="seconds"),
                        "process": row.get("process", ""),
                        "window_title": row.get("window_title", ""),
                        "classification": effective_label(row),
                        "reason": row.get("_reason") or row.get("reason", ""),
                        "confidence": row.get("_confidence", 0),
                        "ocr_status": row.get("ocr_status", ""),
                        "ocr_preview": row.get("ocr_preview", ""),
                    })
            messagebox.showinfo("Export complete", f"Activity exported to:\n{path}")
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc))

    def delete_today_data(self) -> None:
        if not messagebox.askyesno(
            "Delete today's data",
            "This removes today's monitoring rows and corrections from the log.\n"
            "Your saved state will also reset today's study seconds. Continue?",
        ):
            return
        try:
            if LOG_PATH.exists():
                with LOG_PATH.open(newline="", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    fields = reader.fieldnames or []
                    kept = [row for row in reader
                            if parse_ts(row.get("timestamp", "")) is None
                            or parse_ts(row.get("timestamp", "")).date() != dt.date.today()]
                with LOG_PATH.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(kept)
            if CORRECTIONS_PATH.exists():
                keep = []
                with CORRECTIONS_PATH.open(newline="", encoding="utf-8") as f:
                    reader = csv.DictReader(f)
                    fields = reader.fieldnames or []
                    for row in reader:
                        ts = parse_ts(row.get("timestamp", ""))
                        if ts is None or ts.date() != dt.date.today():
                            keep.append(row)
                with CORRECTIONS_PATH.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(keep)
            self.state["study_seconds"] = 0
            self.state["goal_reached"] = False
            engine.save_state(self.state)
            self.load_data()
            self.pages["activity"].refresh_table()
            self.pages["overview"].refresh()
            messagebox.showinfo("Data cleared", "Today's monitoring data was deleted.")
        except Exception as exc:
            messagebox.showerror("Delete failed", str(exc))

    def stop_monitoring(self) -> None:
        try:
            self.stop_event.set()
        except Exception:
            pass
        if self.floating is not None:
            self.floating.destroy()
        self.destroy()

    def override_study(self) -> None:
        now = time.time()
        self.state["manual_study_until"] = now + int(self.cfg.get("study_minutes", 25)) * 60
        self.state["paused_until"] = 0
        self.state["snooze_until"] = 0
        self.state["last_status"] = True
        self.state["last_reason"] = "manual-study"
        self.state["nonstudy_streak"] = 0
        engine.save_state(self.state)
        self.pages["overview"].refresh()

    def override_break(self) -> None:
        now = time.time()
        self.state["paused_until"] = now + int(self.cfg.get("break_minutes", 10)) * 60
        self.state["last_status"] = False
        self.state["last_reason"] = "break-paused"
        engine.save_state(self.state)
        self.pages["overview"].refresh()

    def override_snooze(self) -> None:
        now = time.time()
        self.state["snooze_until"] = now + int(self.cfg.get("snooze_minutes", 10)) * 60
        self.state["last_status"] = True
        self.state["last_reason"] = "snooze"
        engine.save_state(self.state)
        self.pages["overview"].refresh()


def status_pill(parent: tk.Misc, text: str, color: Optional[str] = None) -> tk.Label:
    color = color or STATUS_COLORS.get(text, MUTED)
    bg = "#172033" if text in {"Study", "Manual", "Corrected"} else "#1b1116"
    if text == "Paused":
        bg = "#0d2333"
    elif text == "Unknown":
        bg = "#2a2110"
    elif text == "Non-study":
        bg = "#241116"
    return tk.Label(parent, text=text.upper(), bg=bg, fg=color,
                   font=font(8, "bold"), padx=8, pady=3)


def section_label(parent: tk.Misc, text: str) -> tk.Label:
    return tk.Label(parent, text=text.upper(), bg=parent["bg"], fg=FAINT,
                    font=font(8, "bold"), anchor="w")


def make_entry(parent: tk.Misc, variable: tk.Variable, width: int = 14) -> tk.Entry:
    entry = tk.Entry(parent, textvariable=variable, width=width, bg="#0a1422",
                    fg=TEXT, insertbackground=TEXT, relief="flat", bd=0,
                    highlightthickness=1, highlightbackground=BORDER,
                    highlightcolor=ACCENT, font=font(10))
    return entry


def make_check(parent: tk.Misc, text: str, variable: tk.BooleanVar,
               description: str = "") -> tk.Frame:
    wrap = tk.Frame(parent, bg=parent["bg"])
    check = tk.Checkbutton(wrap, text=text, variable=variable, bg=parent["bg"],
                          fg=TEXT, activebackground=parent["bg"],
                          selectcolor="#0a1422", font=font(10), anchor="w",
                          relief="flat", bd=0, highlightthickness=0)
    check.pack(anchor="w")
    if description:
        tk.Label(wrap, text=description, bg=parent["bg"], fg=MUTED,
                font=font(9), anchor="w", justify="left").pack(fill="x", padx=24, pady=(2, 6))
    return wrap


def make_text(parent: tk.Misc, variable: tk.StringVar, height: int = 4) -> tk.Text:
    text = tk.Text(parent, height=height, bg="#0a1422", fg=TEXT,
                  insertbackground=TEXT, relief="flat", bd=0, wrap="word",
                  font=font(9), highlightthickness=1, highlightbackground=BORDER,
                  highlightcolor=ACCENT)
    text.insert("1.0", variable.get())
    text.configure(scrollbar=None)
    return text


def draw_bar_chart(canvas: tk.Canvas, data: list[tuple[str, float]],
                   color: str = ACCENT, empty_text: str = "No data yet") -> None:
    canvas.delete("all")
    width = max(canvas.winfo_width(), 200)
    height = max(canvas.winfo_height(), 160)
    canvas.configure(bg=PANEL_BG_2)
    left, right, top, bottom = 34, 12, 18, 32
    plot_w = max(10, width - left - right)
    plot_h = max(10, height - top - bottom)
    canvas.create_line(left, height - bottom, width - right, height - bottom,
                     fill=BORDER)
    if not data:
        canvas.create_text(width / 2, height / 2, text=empty_text, fill=MUTED,
                         font=font(10))
        return
    max_value = max([value for _label, value in data] + [1])
    slot = plot_w / len(data)
    bar_w = min(42, max(12, slot * 0.52))
    for index, (label, value) in enumerate(data):
        x = left + slot * index + (slot - bar_w) / 2
        bar_h = (value / max_value) * (plot_h - 18)
        y = height - bottom - bar_h
        canvas.create_rectangle(x, y, x + bar_w, height - bottom,
                             fill=color, outline="")
        canvas.create_text(x + bar_w / 2, height - bottom + 15, text=label,
                         fill=MUTED, font=font(9))
        if value > 0:
            canvas.create_text(x + bar_w / 2, y - 9, text=format_short(value),
                            fill=TEXT, font=font(8, "bold"))


def draw_donut(canvas: tk.Canvas, segments: list[tuple[str, float, str]],
               center_title: str = "", center_value: str = "") -> None:
    canvas.delete("all")
    width = max(canvas.winfo_width(), 220)
    height = max(canvas.winfo_height(), 220)
    canvas.configure(bg=PANEL_BG_2)
    total = sum(value for _label, value, _color in segments)
    cx, cy, outer = width / 2, height / 2, min(width, height) / 2 - 12
    if total <= 0:
        canvas.create_oval(cx - outer, cy - outer, cx + outer, cy + outer,
                         fill=PANEL_BG, outline="")
        canvas.create_text(cx, cy - 8, text=center_title or "No data", fill=MUTED,
                         font=font(10, "bold"))
        if center_value:
            canvas.create_text(cx, cy + 16, text=center_value, fill=FAINT,
                             font=font(9))
        return
    start = -90
    for _label, value, color in segments:
        if value <= 0:
            continue
        extent = 360 * value / total
        canvas.create_arc(cx - outer, cy - outer, cx + outer, cy + outer,
                        start=start, extent=extent, style="pieslice",
                        fill=color, outline=PANEL_BG_2)
        start += extent
    canvas.create_oval(cx - outer * 0.58, cy - outer * 0.58,
                     cx + outer * 0.58, cy + outer * 0.58,
                     fill=PANEL_BG_2, outline="")
    if center_title:
        canvas.create_text(cx, cy - 8, text=center_title, fill=MUTED,
                         font=font(9))
    if center_value:
        canvas.create_text(cx, cy + 16, text=center_value, fill=TEXT,
                         font=font(14, "bold"))


def draw_app_bars(canvas: tk.Canvas, items: list[tuple[str, float]],
                 color: str = ACCENT, empty_text: str = "No app time yet") -> None:
    canvas.delete("all")
    width = max(canvas.winfo_width(), 240)
    height = max(canvas.winfo_height(), 220)
    canvas.configure(bg=PANEL_BG_2)
    if not items:
        canvas.create_text(width / 2, height / 2, text=empty_text, fill=MUTED,
                         font=font(10))
        return
    max_value = max([value for _label, value in items] + [1])
    row_h = 30
    top = 12
    for index, (label, value) in enumerate(items[:8]):
        y = top + index * row_h
        canvas.create_text(14, y + 11, text=label[:24], anchor="w", fill=MUTED,
                         font=font(9))
        bar_x = 150
        bar_w = max(4, (width - bar_x - 80) * (value / max_value))
        canvas.create_rectangle(bar_x, y + 4, bar_x + bar_w, y + 20,
                             fill=color, outline="")
        canvas.create_text(width - 12, y + 12, text=format_short(value),
                        anchor="e", fill=TEXT, font=font(9, "bold"))


def draw_timeline(canvas: tk.Canvas, buckets: list[Optional[str]],
                 empty_text: str = "No activity logged yet today") -> None:
    canvas.delete("all")
    width = max(canvas.winfo_width(), 300)
    height = max(canvas.winfo_height(), 150)
    canvas.configure(bg=PANEL_BG_2)
    if not any(buckets):
        canvas.create_text(width / 2, height / 2, text=empty_text, fill=MUTED,
                         font=font(10))
        return
    left, right, top, bottom = 18, 18, 24, 36
    plot_w = max(10, width - left - right)
    plot_h = max(10, height - top - bottom)
    slot = plot_w / len(buckets)
    colors = {
        "Study": GREEN,
        "Manual": PURPLE,
        "Non-study": "#7f1d1d",
        "Paused": AMBER,
        "Unknown": "#334155",
    }
    for index, state in enumerate(buckets):
        if not state:
            continue
        x = left + slot * index
        canvas.create_rectangle(x + 1, top, x + slot - 2, top + plot_h,
                             fill=colors.get(state, "#334155"), outline="")
    for hour in range(0, 24, 3):
        x = left + (hour / 24) * plot_w
        canvas.create_line(x, top + plot_h, x, top + plot_h + 6, fill=FAINT)
        canvas.create_text(x, top + plot_h + 18, text=f"{hour:02d}:00",
                        fill=FAINT, font=font(8))
    canvas.create_text(left, 10, text="TODAY", fill=FAINT, anchor="w",
                     font=font(8, "bold"))
    legend = [("Study", GREEN), ("Paused", AMBER), ("Non-study", "#7f1d1d")]
    x = width - 190
    for label, color in legend:
        canvas.create_rectangle(x, 12, x + 10, 22, fill=color, outline="")
        canvas.create_text(x + 16, 17, text=label, anchor="w", fill=MUTED,
                         font=font(8))
        x += 92
