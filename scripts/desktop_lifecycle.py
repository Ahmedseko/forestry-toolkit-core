"""
Load, reload, unload, restart and leave a real QGIS many times and fail on a crash or a hang.

    python-qgis scripts/desktop_lifecycle.py [name of a case ...]

On Linux run it with python3 where `qgis` is on the path. Every case has its own new profile and runs without a window.
The plugin is copied from this checkout; dist/ is not touched.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = Path(__file__).with_name("lifecycle_probe.py").resolve()
LIMIT = 120  # seconds for one QGIS


def case(plugin, *steps, leave="menu", sessions=1):
    return {"plugin": plugin, "steps": list(steps), "exit": leave, "sessions": sessions}


CASES = {
    "plain-menu": case(False),
    "plain-window": case(False, leave="window"),
    "plugin-menu": case(True),
    "plugin-used": case(True, "open", "tool", "server"),
    "plugin-used-window": case(True, "open", "tool", "server", leave="window"),
    "plugin-reload": case(True, "open", "server", "reload", "tool"),
    "plugin-unload": case(True, "open", "server", "unload"),
    "plugin-restart": case(True, "open", "tool", "server", sessions=2),
    "approval-waiting": case(True, "open", "server", "approval"),
    "assistant-busy": case(True, "open", "assistant"),
    "connection-busy": case(True, "open", "connection"),
    "unload-busy": case(True, "open", "assistant", "connection", "unload"),
}


def qgis_program():
    if os.name == "nt":  # the launcher sets the prefix (apps/qgis or apps/qgis-ltr) of the QGIS of this Python
        return Path(os.environ["OSGEO4W_ROOT"]) / "bin" / f"{Path(os.environ['QGIS_PREFIX_PATH']).name}-bin.exe"
    return shutil.which("qgis")


def stop_tree(process):
    """Only the QGIS started here and what it started itself (the crash reporter)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        process.kill()
    process.wait()


def session(work, settings, silent):
    report = work / "report.json"
    report.unlink(missing_ok=True)
    env = os.environ.copy()
    for name in ("QGIS_PLUGINPATH", "PYQGIS_STARTUP", "QGIS_AUTH_DB_URI", "QGIS_AUTH_PASSWORD_FILE"):
        env.pop(name, None)
    env.update(QGIS_CUSTOM_CONFIG_PATH=str(work), QGIS_AUTH_DB_DIR_PATH=str(work), PYTHONDONTWRITEBYTECODE="1",
               QT_QPA_PLATFORM="offscreen", PROJ_NETWORK="OFF", TEMP=str(work), TMP=str(work),  # crash reports go here
               FTK_CASE=json.dumps(settings), FTK_REPORT=str(report), FTK_SILENT=silent)
    env.setdefault("DISPLAY", ":0")  # QGIS on Linux will not start without the variable; offscreen opens no display
    command = [str(qgis_program()), "--profiles-path", str(work), "--profile", "test", "--noversioncheck", "--nologo",
               "--code", str(PROBE)]
    started = time.monotonic()
    with open(work / "qgis.log", "wb") as log:
        process = subprocess.Popen(command, cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT)
    crashed = lambda: list(work.glob("qgis-crash-info-*"))  # noqa: E731 - written by the crash handler on Windows
    while process.poll() is None and not crashed() and time.monotonic() - started < LIMIT:
        time.sleep(0.2)
    hung = process.poll() is None and not crashed()
    if process.poll() is None:
        time.sleep(1)  # let the report be written
        stop_tree(process)
    done = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {"reached": [], "error": None}
    if crashed():
        return f"CRASH after {done['reached'][-1:]}"
    if hung:
        return f"HANG after {done['reached'][-1:]} {done['error'] or ''}"
    if process.returncode:
        return f"EXIT CODE {process.returncode} after {done['reached'][-1:]}"
    if done["error"]:
        return "ERROR " + done["error"].strip().splitlines()[-1]
    if done["reached"][-1:] != ["leaving"]:
        return f"STOPPED after {done['reached'][-1:]}"
    return "ok"


def run(name, settings, silent):
    work = Path(tempfile.mkdtemp(prefix=f"ftk_{name}_"))
    profile = work / "profiles" / "test"
    (profile / "QGIS").mkdir(parents=True)
    if settings["plugin"]:
        shutil.copytree(ROOT / "forestry_toolkit", profile / "python" / "plugins" / "forestry_toolkit",
                        ignore=shutil.ignore_patterns("__pycache__"))
    for major in (3, 4):  # no welcome page, no news; the plugin is loaded by QGIS itself, as for a user
        # A new profile fetches missing fonts; while that task runs, QGIS asks "Active Tasks" instead of leaving.
        (profile / "QGIS" / f"QGIS{major}.ini").write_text(
            "[app]\nshow-welcome-page=false\naskToSaveMemoryLayers=false\n"
            "news-feed\\items\\httpsfeedqgisorg\\disabled=true\n\n"
            "[fonts]\ndownloadMissingFonts=false\n\n"
            f"[PythonPlugins]\nforestry_toolkit={'true' if settings['plugin'] else 'false'}\n", encoding="utf-8")
    result = "ok"
    for _ in range(settings["sessions"]):
        result = session(work, settings, silent)
        if result != "ok":
            break
    if result == "ok":
        shutil.rmtree(work, ignore_errors=True)
    else:
        said = (work / "qgis.log").read_text(encoding="utf-8", errors="replace").splitlines()
        result += f"   (kept: {work})" + "".join(f"\n    | {line}" for line in said[-15:])
    return result


def main(names):
    with socket.socket() as silent:  # accepts and never answers, like a service that hangs
        silent.bind(("127.0.0.1", 0))
        silent.listen(16)
        url = f"http://127.0.0.1:{silent.getsockname()[1]}/v1"
        failed = 0
        for name in names or CASES:
            result = run(name, CASES[name], url)
            failed += result != "ok"
            print(f"{name:20} {result}", flush=True)
    print(f"{failed} of {len(names or CASES)} cases failed")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
