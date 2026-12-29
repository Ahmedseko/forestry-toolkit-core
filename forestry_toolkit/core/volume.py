"""Stem, log and tree volume. Standard library only, so hosts without QGIS can use or compare it."""
import math


def basal_area(diameter):
    """Cross-section in m² of a stem or log with a diameter in cm."""
    return math.pi * (diameter / 200) ** 2


def log_volume(formula, length, end1=None, end2=None, middle=None):
    """
    Volume of a log in m³ from its length in m and its diameters in cm. A is the area of a cross-section:

    smalian (A1 + A2) / 2 x L, huber Am x L, newton (A1 + 4 Am + A2) / 6 x L, and the metric brereton formula
    0.7854 x D² x L / 10000, where D is the mean of the two end diameters.
    """
    if formula == "smalian":
        return (basal_area(end1) + basal_area(end2)) / 2 * length
    if formula == "huber":
        return basal_area(middle) * length
    if formula == "newton":
        return (basal_area(end1) + 4 * basal_area(middle) + basal_area(end2)) / 6 * length
    return basal_area((end1 + end2) / 2) * length


def tree_volume(dbh, height, form=0.7, a=None, b=2.0, c=1.0):
    """
    Standing volume in m³ from the DBH in cm and the height in m.

    With a: the local equation a x DBH^b x height^c, where c = 0 needs no height. Without: basal area x height x form.
    """
    if a is None:
        return basal_area(dbh) * height * form
    return a * dbh ** b * (height ** c if c else 1)
