# Study Monitor

**A local, privacy-first focus coach for Windows.** Study Monitor watches the active window, reads visible text with Windows OCR, and helps you see whether your study time is actually happening — without a cloud account, API key, or mandatory camera.

![Study Monitor dashboard](docs/screenshots/overview.png)

Study Monitor is a small desktop app, not a big platform. It runs locally, keeps a simple CSV log, and gives you a clean dashboard with overview, analytics, activity history, settings, and a privacy centre. You can always override a wrong guess with **Study**, **Break**, or **Snooze**.

> This is an accountability helper, not a medical or attention diagnosis. It is a heuristic tool, not proof of what you are thinking or feeling.

---

## Why Study Monitor?

Many focus apps either push you to a cloud dashboard or require constant webcam attention. Study Monitor is deliberately local and lightweight:

- **Window + text first:** it looks at the active application and, when available, the visible text in that window.
- **No mandatory camera:** screen/window detection works with no webcam. Camera/phone detection is optional.
- **No cloud or API key:** OCR runs through Windows built-in OCR; the phone detector runs locally if installed.
- **Human overrides:** if the app guesses wrong, you can force study, pause, or snooze.
- **Useful history:** a CSV log plus a dashboard with trends, app breakdown, focus sessions, and corrections.
- **Private by design:** screenshots/frames are not saved; OCR images are temporary; excluded apps are never read.

---

## Screens

### Overview

![Study Monitor Overview](docs/screenshots/overview.png)

### Analytics

![Study Monitor Analytics](docs/screenshots/analytics.png)

### Activity History

![Study Monitor Activity History](docs/screenshots/activity.png)

### Settings

![Study Monitor Settings](docs/screenshots/settings.png)

### Privacy Centre

![Study Monitor Privacy Centre](docs/screenshots/privacy.png)

Keyboard shortcuts: **Ctrl+1** Overview, **Ctrl+2** Analytics, **Ctrl+3** Activity, **Ctrl+4** Settings, **Ctrl+5** Privacy.

---

## Features

### Dashboard

- Today's study time and daily goal progress.
- Current monitoring status and active app/window context.
- Today's timeline, recent focus sessions, break time, and recent activity.
- Quick **Study 25m**, **Break 10m**, and **Snooze 10m** controls.
- Fresh data from the local monitor without restarting the dashboard.

### Analytics

- Today, last 7 days, best day, and goal consistency.
- Weekly study trend.
- Study vs non-study mix.
- Application-wise study time.
- Recent focus sessions and current streak.

Only metrics that can be calculated from the local log are shown. Empty states are explicit instead of fake numbers.

### Activity History

- Timestamp, application, window title, classification, detection reason, OCR status, and confidence.
- Search and classification filters.
- Detail panel with OCR preview and detection context.
- **Mark as study**, **Mark as not study**, and **Clear correction**.
- Export the current view to CSV.

Corrections are stored locally and applied when the history is loaded. This is useful when OCR misreads a document, a browser tab, or a window title.

### Settings

- Monitoring intervals: signal check, log interval, OCR interval.
- Daily goal, study session length, break length, snooze length, and reminder repeat.
- Reminder text, grace period, and reminder on/off.
- OCR toggle, preview length, and OCR timeout.
- Camera/phone detection toggles.
- Classification rules: study/non-study/excluded processes and title keywords.
- Appearance: accent colour, always-on-top, opacity, and a floating status pill.
- Startup behaviour: launch at Windows login.

### Privacy Centre

- What is captured: active window/process, optional window title, OCR preview, timestamps, and optional camera/phone state.
- What is not captured: keystrokes, clipboard, audio, saved screenshots, cloud uploads.
- OCR status and local data paths.
- Excluded applications.
- Controls to open logs, export activity, delete today's data, or stop monitoring.

---

## How it works

```text
Active window
   ├─ process / executable / window title
   ├─ optional screen capture (PrintWindow/GDI)
   │     └─ temporary PNG
   │           └─ Windows.Media.Ocr (PowerShell)
   │                 └─ text + OCR status
   └─ optional camera frame (only if enabled)
         └─ local phone detector (optional)

Classifier:
   process + title + OCR text + optional phone state
   → Study / Manual / Non-study / Paused / Unknown

Runtime:
   update state.json → append logs/study_log.csv → optional spoken reminder

Dashboard:
   reads state.json + study_log.csv (+ corrections.csv)
```

The monitor checks the active window frequently (default every 3 seconds), writes a summary row every minute (default), and OCRs the window text every 5 minutes (default). All intervals are configurable.

### What counts as study?

The classifier is intentionally practical:

- Code editors and common study apps are treated as study contexts, but clear non-study OCR content can override that.
- Documents/notes/PDF apps need readable text or a study title to count as study; a blank document is not automatically study.
- Browsers are not automatically study. OCR text or a study title matters.
- YouTube is not automatically non-study either; a lecture/tutorial title or text can make it study.
- Excluded apps such as password managers and messengers are not OCR'd.
- If phone detection is enabled and a phone is confirmed in use, phone use can outrank the screen.
- If the camera is off/unavailable, the app does not treat that as distraction; it falls back to screen/window detection.

The exact rules live in `study_monitor.py` and `config.json`. You can edit the process lists and keyword lists to match your workflow.

---

## Requirements

- Windows 10/11 (64-bit).
- Python 3.10+ (tested with Python 3.13.14). Tkinter is bundled with the standard Windows Python installer.
- For the dashboard: standard library Tkinter only.
- For OCR: Windows built-in OCR, accessed through the included PowerShell helper. No extra OCR service.
- Optional phone detection: OpenCV and the included YOLOv8n ONNX model + COCO names.
- Optional camera: a physical webcam. The app does not require a camera.

Install Python packages:

```bat
py -m pip install -r requirements.txt
```

If your default `py`/`python` is not the interpreter where you installed packages, use the same interpreter for the app and the packages.

---

## Quick start

1. Install Python 3.10+ and install dependencies:

   ```bat
   py -m pip install -r requirements.txt
   ```

2. Run from the folder:

   ```bat
   python study_monitor.py
   ```

   Or double-click `run_monitor.bat`.

   On first run, the app uses built-in defaults. To use the included example settings, copy `config.example.json` to `config.json` and edit it. Do not commit your real `config.json` if it contains personal workflow details you do not want to share.

3. Let it run for a few minutes. The dashboard should show today's activity once the log has rows.

4. Open **Settings** and set your daily goal, reminder text, and classification rules. Press **Save settings**.

5. If you want a real webcam/phone check, enable camera/phone detection only after connecting a physical camera. With no camera, leave camera detection off; the app will use screen/window detection.

### Console / one-shot mode

```bat
python study_monitor.py --console
python study_monitor.py --once
```

Useful for checking whether the monitor sees the expected window and OCR status without opening the dashboard.

### Autostart

The included `start_monitor.vbs` is a launcher that starts the app with the tested `pythonw3.13.exe` interpreter. Your Windows Startup item (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Study Monitor.vbs`) now points to this project launcher, so a login restart will bring the dashboard back.

For a portable setup, copy `start_monitor.vbs` into `shell:startup` or create a shortcut to it:

```text
shell:startup
```

Open it with Win+R:

```text
shell:startup
```

The launcher uses the folder it lives in, so keep the `.vbs` and `study_monitor.py` together. If you move the project, update the path in the Startup copy or use a shortcut to the project launcher.

To stop autostart, remove the Startup item or use the app's **Stop** control.

---

## Configuration

Edit `config.json` or use **Settings**. Important keys:

| Key | Default | Meaning |
|---|---:|---|
| `signal_interval_sec` | 3 | How often the active window/camera/phone is checked |
| `log_interval_sec` | 60 | How often a CSV summary row is written |
| `ocr_interval_sec` | 300 | How often window text is OCR'd |
| `daily_goal_min` | 360 | Daily goal in minutes (360 = 6 hours) |
| `study_minutes` | 25 | Manual Study override length |
| `break_minutes` | 10 | Break pause length |
| `snooze_minutes` | 10 | Reminder snooze length |
| `repeat_min` | 15 | Reminder repeat interval; 0 disables reminders |
| `grace_sec` | 30 | Off-task time before a reminder |
| `ocr_enabled` | true | Read window text with Windows OCR |
| `ocr_preview_chars` | 300 | Max OCR preview stored/logged |
| `ocr_timeout_sec` | 15 | OCR timeout |
| `camera_enabled` | false/true | Use camera/phone detection only if a real camera is available |
| `phone_detection_enabled` | true | Local phone detector (needs camera + model) |
| `log_window_title` | true | Store window titles in the log; set false for less privacy |
| `excluded_processes` | password managers/messengers | Apps never OCR'd |
| `study_processes` | editors/study apps | Strong study process hints |
| `nonstudy_processes` | media/social apps | Strong non-study process hints |
| `study_title_keywords` | study words | Title/OCR keyword hints |
| `nonstudy_title_keywords` | non-study words | Title/OCR keyword hints |

`config.json` is user settings, not a secret file. Do not commit real logs or `state.json` if they contain private window titles/OCR text.

---

## Data, privacy, and storage

Everything stays on your machine by default.

### What can be stored

- `state.json`: current day's study seconds, pause/snooze/manual timers, last status, and monitor status fields.
- `logs/study_log.csv`: one summary row per log interval with timestamp, status, reason, confidence, process, optional window title, cumulative study seconds, goal state, OCR status, and a short OCR preview.
- `logs/corrections.csv`: manual corrections you make in Activity History.
- `logs/exports/`: CSV exports you explicitly create.

### What is not stored by default

- Keystrokes, passwords, clipboard contents, and audio are not read.
- Full screenshots and video frames are not saved. The OCR image is temporary and deleted after processing.
- There is no mandatory cloud upload, account, or API key.
- The phone detector processes frames in memory; it does not save frames/video.

### Privacy tips

- Set `log_window_title` to `false` if you do not want window titles in the log.
- Keep password managers/messengers in `excluded_processes`.
- Delete old logs or use **Privacy Centre → Delete today's data** when you need to.
- If you publish the project, do not commit your `state.json` or `logs/*.csv`; the included `.gitignore` excludes them.

### Log columns

`study_log.csv` uses:

```text
timestamp, status, reason, confidence, process, window_title,
study_seconds, goal_reached, ocr_status, ocr_preview
```

`corrections.csv` uses:

```text
timestamp, process, original_status, corrected_status, note, corrected_at
```

---

## Phone detection (optional)

The optional phone detector uses a local YOLOv8n ONNX model and OpenCV. It looks for the COCO “cell phone” class and uses box position/size as a heuristic. A phone that looks held/large is treated as phone use; a phone detected but small/low may be treated as phone on desk.

Important limitations:

- It is not face, gaze, or attention detection.
- It can miss a phone held low or partly hidden.
- It can false-positive on phone-like objects.
- It needs a working camera and the model files.
- If the camera is unavailable, the app falls back to screen/window detection instead of assuming distraction.

The model files are included for convenience. See `models/README.md` and `THIRD_PARTY_NOTICES.md` for licensing notes. If you do not want the phone detector, set `phone_detection_enabled` to false and remove/disable the optional model dependency.

---

## Project structure

```text
StudyMonitor/
  study_monitor.py          # monitoring engine, classification, legacy overlay fallback
  study_app.py              # dashboard UI (Overview/Analytics/Activity/Settings/Privacy)
  ocr_engine.ps1            # Windows.Media.Ocr helper
  phone_detect.py           # optional local phone detector
  models/
    yolov8n.onnx            # optional phone detector weights
    coco.names              # COCO class names
    README.md               # model/license notes
  config.json               # local user settings (gitignored)
  config.example.json      # safe starting config
  state.json                # runtime state (local, gitignored)
  logs/
    study_log.csv           # monitoring history (local, gitignored)
    corrections.csv         # manual corrections (local, gitignored)
    exports/                # explicit CSV exports
  start_monitor.vbs         # hidden launcher
  run_monitor.bat           # normal launcher
  docs/screenshots/         # README screenshots
  requirements.txt
  LICENSE
  README.md
```

`study_monitor.py` contains the engine and the legacy floating-card fallback. `study_app.py` is the current dashboard. The app reads the same local files either way.

---

## Troubleshooting

**The dashboard does not open / falls back to the old card**

Run from a terminal to see the error:

```bat
python study_monitor.py
```

Make sure Tkinter and the dependencies are installed for the same Python interpreter. The old overlay is a fallback, not the current design.

**OCR says no text / unknown**

- Make sure the window is active and has readable text.
- Check **Settings → OCR** is enabled.
- Some apps draw text in ways Windows OCR cannot read; a blank document or a game may be unknown.
- Try a simple text editor/notes window to verify OCR works.

**Camera is unknown / camera test fails**

- Connect a physical webcam.
- Try another camera index; virtual cameras are often outputs, not inputs.
- If you do not need phone detection, leave camera off.

**Window capture fails for some fullscreen/edge cases**

The app uses a Win32 `PrintWindow` path with a GDI bitmap fallback. Some full-screen or hardware-accelerated windows may not capture cleanly. Normal desktop windows are the supported case.

**Autostart does not work**

- Confirm the launcher path and Python executable are correct.
- Check `shell:startup` for a shortcut/item to the project launcher.
- Run the launcher manually once to see errors.
- The monitor uses a single-instance mutex; a second instance exits.

**CSV log is empty**

- Let the app run for at least one log interval (default 60 seconds).
- Check `logs/study_log.csv` exists and is writable.
- Run `python study_monitor.py --console` or `--once` to see a check.

---

## Development

This is a Python/Tkinter desktop app with a local CSV/state backend. There is no separate server or database.

Useful checks:

```bat
python -m py_compile study_monitor.py study_app.py phone_detect.py
python study_monitor.py --once
```

When changing behavior:

- Keep the log/state format backward-compatible where possible.
- Do not log full page text; keep previews bounded.
- Keep OCR/phone processing local and temporary.
- Add tests or manual checks for any classifier change.
- Never commit real logs/state or private window titles.

---

## Contributing

Issues and pull requests are welcome. For a good pull request:

- Describe the problem and the expected behavior.
- Include steps to reproduce and your Windows/Python version.
- Do not include private logs, `state.json`, or OCR previews with personal content.
- Keep the change small and focused.
- Update `README.md` if user-facing behavior changes.

If you add a model or third-party asset, include its license/provenance.

---

## License

Code: **MIT License** — see `LICENSE`.

Third-party components/models have their own terms. See `THIRD_PARTY_NOTICES.md` and `models/README.md`.

The phone detector weights are included for convenience; check the upstream license before commercial use. If you cannot comply with the upstream terms, remove the optional model/phone detector rather than assuming the MIT license covers it.

---

## Disclaimer

Study Monitor is provided as-is, for accountability and habit-tracking. It can be wrong, especially with OCR, window titles, blended windows, or ambiguous content. Use the manual controls. Do not rely on it as medical, safety, or professional advice.