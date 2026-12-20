# Optional phone-detector model files

These files are only used by the optional phone detector in `phone_detect.py`:

- `yolov8n.onnx` — exported YOLOv8n ONNX weights.
- `coco.names` — COCO class names; the detector uses the “cell phone” class.

The phone detector runs locally through OpenCV's DNN module. It does not upload frames or model data.

## Licensing note

YOLOv8/YOLOv8n is © Ultralytics. The upstream project is distributed under the AGPL-3.0 license unless a commercial license is obtained. These weights are included here as a convenience for the original author's setup.

If you plan to use this repository commercially or in a way that does not comply with the upstream model terms, remove `models/` and `phone_detect.py`, or obtain the appropriate commercial license. Check the current upstream license and model provenance before redistributing.

The main application code is MIT licensed; the model weights may have separate terms.