"""Write docs/USER_GUIDE.md: docs/user_guide_intro.md plus one section per algorithm from its own help text.

Run with the QGIS Python from the repository root: python-qgis scripts/user_guide.py. tests/test_i18n.py fails when
the guide is not up to date.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests import env  # noqa: E402 - an isolated QGIS with the provider registered
from qgis.core import QgsProcessingParameterDefinition as Parameter  # noqa: E402


def markdown():
    algorithms = env.PROVIDER.algorithms()
    out = [(ROOT / "docs" / "user_guide_intro.md").read_text(encoding="utf-8").rstrip(), "", "## Tools", ""]
    groups = {}
    for algorithm in algorithms:
        groups.setdefault(algorithm.group(), []).append(algorithm)
    out += [f"* [{group}](#{group.lower().replace(' ', '-')}) ({len(found)})" for group, found in groups.items()]
    for group, found in groups.items():
        out += ["", f"## {group}"]
        for a in sorted(found, key=lambda x: x.displayName()):
            out += ["", f'<a id="{a.name()}"></a>', "", f"### {a.displayName()}", "", f"`forestry:{a.name()}`", "",
                    a.shortHelpString().strip()]
            names = []
            for p in a.parameterDefinitions():
                if p.flags() & Parameter.Flag.FlagHidden or p.isDestination():
                    continue
                optional = " (optional)" if p.flags() & Parameter.Flag.FlagOptional else ""
                advanced = " (advanced)" if p.flags() & Parameter.Flag.FlagAdvanced else ""
                names.append(f"* {p.description()}{optional}{advanced}")
            results = [f"* {o.description()}" for o in a.outputDefinitions()]
            if names:
                out += ["", "Inputs:", "", *names]
            if results:
                out += ["", "Results:", "", *results]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    (ROOT / "docs" / "USER_GUIDE.md").write_text(markdown(), encoding="utf-8", newline="\n")
    print(len(env.PROVIDER.algorithms()), "tools written")
