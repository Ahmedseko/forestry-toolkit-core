"""Run with the QGIS Python launcher. Exercise a freshly packaged copy in a new desktop profile."""
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from package import build


def main():
    work = Path(tempfile.mkdtemp(prefix="ftk_desktop_"))
    print("Isolated desktop:", work, flush=True)
    target = work / "profiles" / "smoke" / "python" / "plugins"
    with zipfile.ZipFile(build()) as archive:
        archive.extractall(target)
    # Keep QGIS's own startup feed offline. A pending feed callback can crash Qt 6 during the probe.
    settings = work / "profiles" / "smoke" / "QGIS"
    settings.mkdir(exist_ok=True)
    for major in (3, 4):
        (settings / f"QGIS{major}.ini").write_text(
            "[app]\nshow-welcome-page=false\nnews-feed\\items\\httpsfeedqgisorg\\disabled=true\n", encoding="utf-8")
    # The launcher sets the prefix (apps/qgis or apps/qgis-ltr); test the QGIS that matches this Python.
    executable = Path(os.environ["OSGEO4W_ROOT"]) / "bin" / f"{Path(os.environ['QGIS_PREFIX_PATH']).name}-bin.exe"
    env = os.environ.copy()
    for name in ("QGIS_PLUGINPATH", "PYQGIS_STARTUP", "QGIS_AUTH_DB_URI", "QGIS_AUTH_PASSWORD_FILE"):
        env.pop(name, None)
    env.update(FTK_SMOKE=str(work), QGIS_CUSTOM_CONFIG_PATH=str(work), QGIS_AUTH_DB_DIR_PATH=str(work),
               PYTHONDONTWRITEBYTECODE="1", QT_QPA_PLATFORM=os.environ.get("FTK_PLATFORM", "offscreen"),
               PROJ_NETWORK="OFF")
    command = [str(executable), "--profiles-path", str(work), "--profile", "smoke", "--noversioncheck",
               "--nologo", "--noplugins", "--code", str(Path(__file__).with_name("desktop_probe.py").resolve())]
    process = subprocess.Popen(command, cwd=work, env=env)
    try:
        code = process.wait(timeout=240)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"No clean desktop exit. Inspect isolated PID {process.pid} in {work}")
    report = json.loads((work / "result.json").read_text(encoding="utf-8"))
    print(json.dumps(report, indent=2))
    if code or not report.get("passed"):
        raise SystemExit(code or 1)


if __name__ == "__main__":
    main()
