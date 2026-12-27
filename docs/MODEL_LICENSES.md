# Models and their licences

**The plugin ships no model and no training data.** The detectors that need a model (tree detection with ONNX,
road extraction with ONNX) read a file that you choose. Everything else works without one.

## Why no model is bundled

The reference projects of this plugin contain ONNX files. Each was checked before this decision:

| Reference file | Origin | Why it is not included |
| --- | --- | --- |
| `sawit_detector*.onnx` (oil palm) | Trained with Ultralytics YOLO, which is AGPL-3.0; part of the training data is the Roboflow set `nur-byq0f/palm-detection-4qh3m` (CC BY 4.0) | AGPL-3.0 does not combine with the licence of this plugin without extra terms, and the attribution chain of the data was not verified |
| `sawit_detector_v5` | Trained on the author's own images | Same Ultralytics terms; the images are not published |
| `road_unet.onnx` | Trained on the Massachusetts Roads dataset | The redistribution terms of that dataset are unclear |

A model that you choose keeps its own licence. If you export a model with Ultralytics, its AGPL-3.0 terms apply to
that model. Check the licence before you share a model or results that depend on it.

## What a model must look like

| Tool | Input | Output |
| --- | --- | --- |
| Detect trees (ONNX) | 1 × 3 × size × size, float32 RGB from 0 to 1 | YOLOv8-style 1 × (4 + classes) × boxes, without built-in NMS |
| Extract roads (ONNX) | 1 × 3 × size × size, float32 RGB from 0 to 1 | 1 × 1 × size × size, probability or logit of road per pixel |

An ONNX file is data for ONNX Runtime, not Python code. Still, load only files from a source you trust.
