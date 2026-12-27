"""
Time and peak memory of typical heavy tools on synthetic data of growing size.

python-qgis scripts/benchmark.py            all cases, each in a new process, so that the memory peak is its own
python-qgis scripts/benchmark.py CASE SIDE  one case on a SIDE x SIDE raster; prints one JSON line
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SIDES = (2000, 4000, 8000)
CASES = ("trees_rgb", "trees_chm", "ndvi", "watershed", "change")


def peak_mb():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in ("peak", "working", "a", "b", "c", "d", "pagefile", "peak_pagefile")]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi")
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        return counters.peak / 1e6
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1e3 if sys.platform != "darwin" else 1e6)


def data(case, side, env, np):
    """Parameters of one run. 10 cm imagery and 1 m elevation, like drone and LiDAR products."""
    rng = np.random.default_rng(1)
    if case == "trees_rgb":
        positions = [(x + rng.uniform(-1, 1), y + rng.uniform(-1, 1))
                     for x in np.arange(5, side * 0.1 - 4, 9.0) for y in np.arange(5, side * 0.1 - 4, 9.0)]
        image = np.empty((3, side, side), np.uint8)
        image[0], image[1], image[2] = 150, 120, 95
        r, px = 33, 0.1
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
        dome = np.clip(1 - (xx ** 2 + yy ** 2) / r ** 2, 0, 1)
        for x, y in positions:
            row, col = int(y / px), int(x / px)
            part = image[:, row - r:row + r + 1, col - r:col + r + 1]
            for band, (low, gain) in enumerate(((20, 60), (60, 110), (15, 40))):
                part[band][dome > 0] = (low + gain * dome[dome > 0]).astype(np.uint8)
        return "treedetection", {"INPUT": env.raster(image, 0.1), "PROFILE": 1}
    if case == "trees_chm":
        chm = rng.random((side, side)).astype(np.float32) * 2
        yy, xx = np.mgrid[-6:7, -6:7]
        crown = np.clip(1 - (xx ** 2 + yy ** 2) / 36, 0, 1).astype(np.float32) * 20
        for row in range(10, side - 10, 20):
            for col in range(10, side - 10, 20):
                part = chm[row - 6:row + 7, col - 6:col + 7]
                np.maximum(part, crown, out=part)
        return "treedetectionchm", {"INPUT": env.raster(chm, 0.5)}
    if case == "ndvi":
        image = rng.integers(1, 10000, (4, side, side), dtype=np.uint16)
        return "spectralindex", {"INPUT": env.raster(image, 10.0), "SENSOR": 3}  # Planet, 4 bands
    yy, xx = np.mgrid[0:side, 0:side].astype(np.float32)
    dem = 100 + 30 * np.sin(xx / 300) + 20 * np.cos(yy / 170) + 0.01 * yy + rng.random((side, side)).astype(np.float32)
    if case == "watershed":
        return "watershed", {"INPUT": env.raster(dem.astype(np.float32), 1.0), "MIN_AREA": 1.0}
    after = dem.copy()
    after[side // 4:side // 2, side // 4:side // 2] -= 25
    return "vegetationchange", {"BEFORE": env.raster(dem, 10.0, name="before.tif"),
                                "AFTER": env.raster(after, 10.0, name="after.tif")}


def one(case, side):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tests import env
    import numpy as np
    name, parameters = data(case, side, env, np)
    before, start = peak_mb(), time.perf_counter()
    env.run(name, **parameters)
    print(json.dumps({"case": case, "side": side, "seconds": round(time.perf_counter() - start, 1),
                      "peak_mb": round(peak_mb()), "setup_peak_mb": round(before)}), flush=True)


def main():
    python = [sys.executable, str(Path(__file__).resolve())]
    for case in CASES:
        for side in SIDES:
            try:
                done = subprocess.run([*python, case, str(side)], capture_output=True, text=True, timeout=900)
                line = [x for x in done.stdout.splitlines() if x.startswith("{")]
                error = done.stderr[-400:]
            except subprocess.TimeoutExpired:
                line, error = [], "over 900 s"
            print(line[-1] if line else json.dumps({"case": case, "side": side, "error": error}), flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        one(sys.argv[1], int(sys.argv[2]))
    else:
        main()
