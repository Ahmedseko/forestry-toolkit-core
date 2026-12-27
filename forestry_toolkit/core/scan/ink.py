"""The ink of a scanned sheet: how dark it is, where it is and how wide the strokes are."""
import numpy as np
from scipy import ndimage as ndi

from ..common import Feedback, step

BLOCK = 32          # pixels; paper brightness is measured once per block
SMOOTH = 0.8        # pixels; takes out scanner noise, keeps lines of 1 to 2 pixels
MAX_PIXELS = 4e8    # about an A0 sheet at 500 dpi: 2.4 GB of memory
LUMA = np.array([0.299, 0.587, 0.114], np.float32)  # ITU-R BT.601 weights of red, green and blue


def _brightness(raster, window, band):
    if band is None and raster.count >= 3:
        return np.tensordot(LUMA, raster.read((1, 2, 3), *window), 1)
    data = raster.read((band or 1,), *window)[0]
    table = raster.ds.GetRasterBand(band or 1).GetColorTable()
    if table is None:
        return data
    entries = np.array([table.GetColorEntry(i)[:3] for i in range(table.GetCount())], np.float32) @ LUMA
    return entries[np.clip(data, 0, len(entries) - 1).astype(int)]


def _linear(positions, count):
    """Matrix that interpolates linearly from `count` block values to pixel positions given in blocks."""
    return np.stack([np.interp(positions, np.arange(count), row) for row in np.eye(count)], axis=1).astype(np.float32)


def contrast(raster, band=None, feedback=Feedback()):
    """
    How much darker each pixel is than the paper around it: uint8, 0 = paper, 255 = black.

    Dividing by the local paper brightness takes out shadows, yellowed edges and uneven lighting, so one threshold
    fits the whole sheet.
    """
    if raster.width * raster.height > MAX_PIXELS:
        raise ValueError(f"The sheet has {raster.width * raster.height / 1e6:.0f} million pixels. "
                         f"Clip it or save it at a lower resolution (at most {MAX_PIXELS / 1e6:.0f} million).")
    bands = (1, 2, 3) if band is None and raster.count >= 3 else (band or 1,)
    tiles = raster.tiles(BLOCK * 64)
    paper = np.zeros((-(-raster.height // BLOCK), -(-raster.width // BLOCK)), np.float32)
    for i, t in enumerate(tiles):
        step(feedback, i, 2 * len(tiles))
        half = _brightness(raster, (t.x, t.y, t.w, t.h), band)[::2, ::2]  # every second pixel is enough here
        n = BLOCK // 2
        rows, cols = -(-half.shape[0] // n), -(-half.shape[1] // n)
        blocks = np.pad(half, ((0, rows * n - half.shape[0]), (0, cols * n - half.shape[1])), mode="edge")
        blocks = blocks.reshape(rows, n, cols, n).swapaxes(1, 2).reshape(rows, cols, n * n)
        # The brighter three quarters are paper, unless ink covers most of the block: the median filter solves that.
        paper[t.y // BLOCK:t.y // BLOCK + rows, t.x // BLOCK:t.x // BLOCK + cols] = np.percentile(blocks, 75, axis=2)
    paper = np.maximum(ndi.median_filter(paper, 9, mode="nearest"), 1e-3)

    out = np.zeros((raster.height, raster.width), np.uint8)
    for i, t in enumerate(raster.tiles(BLOCK * 64, 4)):
        step(feedback, len(tiles) + i, 2 * len(tiles))
        window = (t.rx, t.ry, t.rw, t.rh)
        level = (_linear((np.arange(t.ry, t.ry + t.rh) + 0.5) / BLOCK - 0.5, paper.shape[0]) @ paper
                 @ _linear((np.arange(t.rx, t.rx + t.rw) + 0.5) / BLOCK - 0.5, paper.shape[1]).T)
        dark = 255.0 * (1.0 - _brightness(raster, window, band) / level)
        dark[~raster.mask(bands, *window)] = 0
        dark = ndi.gaussian_filter(np.clip(dark, 0, 255), SMOOTH)
        out[t.y:t.y + t.h, t.x:t.x + t.w] = np.rint(dark[t.y - t.ry:t.y - t.ry + t.h, t.x - t.rx:t.x - t.rx + t.w])
    return out


def thresholds(dark, strong=None):
    """(low, high) ink limits: Otsu's threshold, kept clear of the paper noise; low is for the faded parts of a line."""
    counts = np.bincount(dark.ravel(), minlength=256).astype(float)
    share = np.cumsum(counts) / counts.sum()
    middle, upper = np.searchsorted(share, (0.5, 0.8413))
    noise = max(upper - middle, 1)
    if strong is None:
        level = np.arange(256)
        mean = np.cumsum(counts * level) / counts.sum()
        with np.errstate(divide="ignore", invalid="ignore"):
            between = (mean[-1] * share - mean) ** 2 / (share * (1 - share))
        strong = np.clip(np.nanargmax(np.where(np.isfinite(between), between, 0)), max(25, middle + 6 * noise), 145)
    return float(max(0.7 * strong, min(middle + 4 * noise, strong))), float(strong)


def ink_mask(dark, low, high):
    """Ink with hysteresis: everything darker than `low` that is connected to something darker than `high`."""
    labels, count = ndi.label(dark > low, np.ones((3, 3)))
    keep = np.zeros(count + 1, bool)
    keep[labels[dark > high]] = True
    keep &= np.bincount(labels.ravel(), minlength=count + 1) >= 6  # fewer pixels are dirt
    keep[0] = False
    mask = keep[labels]
    # Pinholes in a stroke would become tiny loops.
    holes, count = ndi.label(~mask)
    return mask | (np.bincount(holes.ravel(), minlength=count + 1) <= 8)[holes]


def stroke_widths(mask):
    """
    Width of the stroke at or next to each pixel, in whole pixels (uint8), from the distance to the paper.

    Strip by strip to save memory. "Next to", because a first rough line can run a few pixels beside the middle.
    """
    out = np.zeros(mask.shape, np.uint8)
    for y in range(0, len(mask), 2048):
        top = max(0, y - 128)
        distance = ndi.distance_transform_edt(mask[top:y + 2048 + 128])[y - top:y - top + 2048]
        out[y:y + 2048] = np.where(distance > 0, np.clip(np.rint(2 * distance - 0.5), 1, 255), 0)
    return ndi.maximum_filter(out, 9)
