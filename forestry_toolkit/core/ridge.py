"""
Thin lines in an RGB image, such as narrow tracks: the array maths that every host shares.

Needs only numpy and scipy. The host reads the pixels, in windows that overlap by margin().
"""
import numpy as np
from scipy import ndimage

from .common import EXG

# Smoothing widths in metres for tracks of about 3 to 8 m, and the smallest ridge strength (0-255 scale).
# Chosen on six areas with mapped OpenStreetMap roads and checked on five others, see docs/BENCHMARKS.md.
RIDGE_SIGMAS, RIDGE_CONTRAST = (1.5, 2.5, 4.0), 10.0
SMOOTH_M = 8.0  # the ragged edges of a bare strip move its centre line by some metres
TILE = 1024  # pixels of one window


def margin(px_m):
    """Pixels around a window that its result depends on."""
    return int(4 * max(s / px_m for s in RIDGE_SIGMAS)) + int(5 / px_m) + 2


def lines(r, g, b, valid, px_m, contrast=RIDGE_CONTRAST):
    """
    True where a thin line is less green than the ground on both sides of it.

    The line strength is taken from the Hessian of the bareness -(2G - R - B) at the widths of RIDGE_SIGMAS (Steger
    1998, "An unbiased detector of curvilinear structures"): strongly curved across the line, hardly along it. Ground as
    green as vegetation is left out.
    """
    green = np.where(valid, 2 * g - r - b, 0).astype(np.float32)
    strength = np.zeros(green.shape, np.float32)
    for sigma in (s / px_m for s in RIDGE_SIGMAS):
        rr, cc, rc = (-ndimage.gaussian_filter(green, sigma, order=order) * sigma * sigma
                      for order in ((2, 0), (0, 2), (1, 1)))
        root = np.sqrt((rr - cc) ** 2 + 4 * rc * rc)
        low, high = (rr + cc - root) / 2, (rr + cc + root) / 2
        strength = np.maximum(strength, np.where(low < 0, -low - np.abs(high), 0))
    solid = ndimage.binary_erosion(valid, iterations=max(1, int(5 / px_m)), border_value=1)
    return solid & (strength > contrast) & (green < EXG)
