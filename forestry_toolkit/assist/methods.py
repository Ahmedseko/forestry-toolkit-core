"""
Which method stands behind a number: for the algorithms that offer several, the values that decide the result, what
they assume, and what differs from an earlier run. So that a model neither hides nor swaps a method.
"""
from qgis.core import QgsProcessingParameterDefinition

from ..i18n import tr

# algorithm: (quantity it gives, parameters that decide what the number means, what is assumed)
METHODS = {
    "forestry:treevolume": (
        "volume", ("METHOD", "FORM", "A", "B", "C", "DBH", "HEIGHT"),
        ("A form factor fits one kind of height: 0.7 is for the bole height of dipterocarps. Check which height the "
         "field holds.",)),
    "forestry:treebiomass": (
        "biomass", ("EQUATION", "DBH", "HEIGHT", "DENSITY_FIELD", "DENSITY", "STRESS", "ROOT", "FRACTION",
                    "A", "B", "C", "D"),
        ("An equation holds for the forest type and diameters it was made from. The result is an estimate, not a "
         "measurement.",)),
    "forestry:volumebiomass": (
        "biomass", ("VOLUME", "DENSITY_FIELD", "DENSITY", "BEF", "ROOT", "FRACTION"),
        ("The default expansion factor 1.74 is for broadleaved forest with 190 t/ha of stem biomass or more (Brown "
         "1997).", "The default below-ground ratio 0.21 is for tropical rainforest in Asia (IPCC 2019).")),
    "forestry:logvolume": (
        "log volume", ("FORMULA", "LENGTH", "D1", "DM", "D2"), ("National rules for rounding logs are not applied.",)),
    "forestry:carbonstock": (
        "carbon stock", ("KIND", "CARBON", "PLOT", "PLOT_AREA"),
        ("Trees that were not measured are not added.",)),
    "forestry:standtable": (
        "stand table", ("DBH", "VOLUME", "HEIGHT", "PLOT_AREA", "WIDTH", "START"),
        ("Figures per hectare depend on the plot area that was given.",)),
}
# Choosing another of these than the default changes the number; the user is asked whatever the mode.
CRITICAL = ("METHOD", "EQUATION", "FORMULA", "FORM", "DENSITY", "STRESS", "BEF", "ROOT", "FRACTION", "A", "B", "C", "D",
            "DBH", "HEIGHT", "VOLUME")
_OWN = {"forestry:treevolume": ("METHOD", 1), "forestry:treebiomass": ("EQUATION", 10)}  # choice that uses A, B, C, D


def method(algorithm, given):
    """What a run with these parameters computes, or None for an algorithm with one way only."""
    found = METHODS.get(algorithm.id())
    if not found:
        return None
    quantity, names, assumed = found
    own = _OWN.get(algorithm.id())
    uses_own = bool(own) and int(given.get(own[0]) or 0) == own[1]
    values = []
    for name in names:
        parameter = algorithm.parameterDefinition(name)
        if parameter is None or parameter.flags() & QgsProcessingParameterDefinition.Flag.FlagHidden:
            continue
        value = given.get(name, parameter.defaultValue())
        if value in (None, "") or (own and name in ("A", "B", "C", "D") and not uses_own):
            continue
        if (name == "FORM" and uses_own) or (name == "STRESS" and int(given.get("EQUATION") or 0) != 1):
            continue
        changed = name in given and str(given[name]) != str(parameter.defaultValue())
        if parameter.type() == "enum":
            value = parameter.options()[int(value)]
        values.append({"parameter": name, "name": parameter.description(), "value": value,
                       "chosen_by": "assistant" if changed else "default"})
    return {"algorithm": algorithm.id(), "name": algorithm.displayName(), "quantity": quantity, "values": values,
            "assumptions": [tr(text) for text in assumed]}


def _signature(found):
    return {"algorithm": found["algorithm"], **{v["parameter"]: str(v["value"]) for v in found["values"]}}


def notes(found, before):
    """What the user should see before a run: values that the model chose, and a change of method."""
    if not found:
        return []
    out = []
    chosen = [f"{v['name']}: {v['value']}" for v in found["values"]
              if v["chosen_by"] == "assistant" and v["parameter"] in CRITICAL]
    if chosen:
        out.append(tr("The assistant chose these instead of the defaults: {values}").format(values="; ".join(chosen)))
    now, old = _signature(found), before and _signature(before)
    if old and old != now:
        keys = [k for k in dict.fromkeys([*old, *now]) if old.get(k) != now.get(k)]
        differs = "; ".join(f"{k}: {old.get(k, '-')} → {now.get(k, '-')}" for k in keys)
        out.append(tr("The method for {quantity} differs from the one used before: {differs}").format(
            quantity=tr(found["quantity"]), differs=differs))
    return out


def brief(found):
    """The method as a result carries it: each value once, under its name with unit, to save tokens."""
    chosen = [v["name"] for v in found["values"] if v["chosen_by"] == "assistant"]
    return {"name": found["name"], "quantity": found["quantity"],
            "values": {v["name"]: v["value"] for v in found["values"]},
            **({"chosen_by_assistant": chosen} if chosen else {}), "assumptions": found["assumptions"]}


def lines(shown):
    """A brief method as a few lines of text, for the card of a result."""
    out = [shown["name"]] + [f"{name}: {value}" for name, value in shown["values"].items()]
    return "\n".join(out + shown["assumptions"])
