# Security and privacy

Study Monitor is designed to run locally and avoid collecting more data than needed.

## Design rules

- No cloud account, mandatory API key, or telemetry service.
- OCR uses the local Windows OCR engine.
- The optional phone detector runs locally through OpenCV/ONNX.
- Full screenshots/video frames are not saved; OCR images are temporary.
- Excluded applications are not OCR'd.
- Log/state files are local and should be treated as potentially private.

## What you should protect

- `state.json` and `logs/*.csv` can contain window titles, app names, and short OCR previews.
- `config.json` can contain personal process/keyword lists.
- Exports in `logs/exports/` are copies of log data.
- Do not publish these files in a public repository. The included `.gitignore` excludes them.

## Reporting a issue

If you find a privacy or security problem, please avoid posting private logs or window contents in a public issue. Describe the problem abstractly, redact personal data, and contact the repository owner through a private channel if available.

## Limits

This is a local accountability helper. It is not a security boundary, a medical device, or a guarantee of attention. OCR and heuristic classification can be wrong. Keep manual overrides in the loop.