"""core/ is shared with future hosts (ArcGIS Pro, GeoLibre, RustGIS), so it must import without QGIS or Qt."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODE = """
import importlib, pathlib, sys
sys.modules["qgis"] = sys.modules["PyQt5"] = sys.modules["PyQt6"] = None  # any import of them now fails
root = pathlib.Path("forestry_toolkit/core")
for path in sorted(root.rglob("*.py")):
    parts = path.with_suffix("").parts
    importlib.import_module(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
print("ok")
"""


class Standalone(unittest.TestCase):
    def test_core_imports_without_qgis(self):
        done = subprocess.run([sys.executable, "-c", CODE], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.stdout.strip(), "ok", done.stderr[-2000:])
