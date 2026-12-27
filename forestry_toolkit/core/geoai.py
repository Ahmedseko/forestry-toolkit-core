"""Optional local inference for square RGB ONNX models. No model or runtime is needed at import time."""

import numpy as np


def _input_size(inputs):
    """NCHW float input with a single RGB image. Choose 640 for a fully dynamic spatial size."""
    message = "Choose a model with one float32 RGB input of shape 1 x 3 x size x size."
    if len(inputs) != 1 or inputs[0].type != "tensor(float)" or len(inputs[0].shape or ()) != 4:
        raise ValueError(message)
    batch, channels, height, width = inputs[0].shape
    if (isinstance(batch, int) and batch != 1) or (isinstance(channels, int) and channels != 3):
        raise ValueError(message)
    sides = {n for n in (height, width) if isinstance(n, int)}
    if len(sides) > 1:
        raise ValueError(message)
    side = sides.pop() if sides else 640
    # A 4096 x 4096 float32 input already takes 192 MiB before any intermediate activations.
    if not 1 <= side <= 4096:
        raise ValueError("Choose an ONNX model with input side length between 1 and 4096 pixels.")
    return side


class RgbModel:
    """Load a user-provided ONNX file on CPU, optionally trying supported local accelerators first."""

    def __init__(self, path, gpu=False):
        try:
            import onnxruntime as runtime
        except (ImportError, OSError) as e:
            raise ValueError("ONNX inference needs the optional Python package 'onnxruntime'. See Settings > Optional "
                             "packages, or use an RGB method without a model.") from e
        available = runtime.get_available_providers()
        cpu = ["CPUExecutionProvider"]
        accelerators = ("CUDAExecutionProvider", "DmlExecutionProvider", "CoreMLExecutionProvider")
        wanted = [p for p in accelerators if gpu and p in available]
        try:
            try:
                self.session = runtime.InferenceSession(str(path), providers=wanted + cpu)
            except Exception:  # Some builds list a GPU provider even when its driver cannot initialise.
                if not wanted:
                    raise
                self.session = runtime.InferenceSession(str(path), providers=cpu)
        except Exception as e:  # ONNX Runtime has several platform-specific exceptions.
            raise ValueError(f"Cannot load the model '{path}': {e}") from e
        inputs = self.session.get_inputs()
        self.size = _input_size(inputs)
        self.input = inputs[0]
        self.provider = self.session.get_providers()[0]

    def predict(self, image):
        """Run one channel-first RGB tile and return the first output."""
        try:
            out = self.session.run(None, {self.input.name: image[None]})[0]
        except Exception as e:
            raise ValueError(f"The model could not process an RGB tile of {self.size} x {self.size} pixels: {e}") from e
        if not isinstance(out, np.ndarray) or out.dtype.kind != "f" or not np.isfinite(out).all():
            raise ValueError("The model must return a floating-point array without NaN or infinite values.")
        return out


def check_rgb(raster, bands):
    if len(bands) != 3 or any(not 1 <= b <= raster.count or b == raster.alpha for b in bands):
        raise ValueError("Choose three existing RGB bands. An alpha mask cannot be used as a colour band.")
    if not raster.wkt or min(raster.px_m, raster.py_m) <= 0:
        raise ValueError("The input image needs a defined CRS and positive pixel sizes.")
