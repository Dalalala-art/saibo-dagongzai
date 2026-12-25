"""Windows app entry point. All paths are private to this process and its children."""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "赛博打工崽/workbench"
TABLET = ROOT / "templates/medical-tablet"
RT = ROOT / "runtime"
HOME = Path(os.getenv("SAIBO_HOME") or Path(os.environ["LOCALAPPDATA"]) / "SaiboStudio")
BIN = HOME / "tools/ffmpeg-9.1"
MODEL = HOME / "models/large-v3"


def configure():
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    if sys.stderr:
        sys.stderr.reconfigure(encoding="utf-8")
    for folder in (HOME, HOME/"media/doctor_sfx", HOME/"media/doctor_bgm", HOME/"exports"):
        folder.mkdir(parents=True, exist_ok=True)
    os.environ.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                      CYBERSTUDIO_PYTHON=sys.executable, MEDICAL_ASR_PYTHON=sys.executable,
                      CYBERSTUDIO_MEDIA_DIR=str(HOME/"media"),
                      CYBERSTUDIO_NODE_MODULES=str(RT/"node/node_modules"),
                      NODE_PATH=str(RT/"node/node_modules"), PLAYWRIGHT_BROWSERS_PATH=str(RT/"browser"),
                      CYBERSTUDIO_CODEX=str(RT/"codex/codex.exe"),
                      SAIBO_HOME=str(HOME), SAIBO_WIN_VERSION="1.1.0")
    os.environ.setdefault("CYBERSTUDIO_MODEL", "auto")
    os.environ.setdefault("CYBERSTUDIO_EFFORT", "high")
    os.environ.setdefault("MEDICAL_ASR_MODEL", str(MODEL))
    paths = [WORK, TABLET]
    os.environ["PYTHONPATH"] = os.pathsep.join(map(str, paths))
    sys.path[:0] = list(map(str, paths))
    programs = Path(os.environ.get("ProgramFiles",r"C:\Program Files"))
    blender = sorted((programs/"Blender Foundation").glob("Blender *"),reverse=True)
    paths = [RT/"python", RT/"node", RT/"codex", BIN, *blender]
    os.environ["PATH"] = os.pathsep.join([*map(str,paths),os.environ.get("PATH","")])
    # Prevent CreateProcess from searching a writable job directory for executables.
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"


if __name__ == "__main__":
    configure()
    import server
    import first_run
    if sys.argv[1:] == ["--verify"]:
        first_run.self_test()
    elif sys.argv[1:] == ["--verify-media"]:
        first_run.ensure_ffmpeg()
        first_run.verify_ffmpeg()
    else:
        sys.argv[1:] = ["--data",str(HOME/"jobs"),"--export",str(HOME/"exports"),*sys.argv[1:]]
        server.main(first_run)
