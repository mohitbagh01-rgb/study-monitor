# Third-party notices

Study Monitor includes or uses the following third-party components. Their licenses apply in addition to the project's MIT license for the original code.

- **OpenCV / OpenCV DNN** — used by the optional phone detector. OpenCV is licensed under the Apache License 2.0. See the OpenCV project license.
- **NumPy** — used by the optional phone detector. NumPy has its own BSD-style license.
- **pyttsx3** — used for local text-to-speech. See the pyttsx3 project license.
- **pywin32** — Windows bindings for process/window utilities. See the pywin32 project license.
- **Pillow** — image handling. See the Pillow license.
- **Windows.Media.Ocr** — Windows built-in OCR, accessed through the included PowerShell helper. It is part of Microsoft Windows; see Microsoft's terms.
- **YOLOv8 / YOLOv8n model weights** — © Ultralytics. The upstream project/model is distributed under AGPL-3.0 unless a commercial license is obtained. See `models/README.md`.

The included ONNX weights are provided as a convenience. If you cannot comply with the upstream model terms, remove the optional phone detector and model files.