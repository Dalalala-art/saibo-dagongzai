"""macOS application entry point. No writes to the signed application tree."""
import os
from pathlib import Path
import runpy
import sys

import certifi

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "赛博打工崽/workbench"
TABLET = ROOT / "templates/medical-tablet"
RT = ROOT / "runtime"
HOME = Path(os.getenv("SAIBO_HOME") or Path.home() / "Library/Application Support/SaiboStudio").resolve()


def configure():
    os.umask(0o077)
    for sub in ("", "media/doctor_sfx", "media/doctor_bgm", "exports", "jobs"):
        (HOME/sub).mkdir(mode=0o700, parents=True, exist_ok=True)
    os.environ.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                      PYTHONNOUSERSITE="1", SSL_CERT_FILE=certifi.where(), REQUESTS_CA_BUNDLE=certifi.where(),
                      CYBERSTUDIO_PYTHON=sys.executable, MEDICAL_ASR_PYTHON=sys.executable,
                      CYBERSTUDIO_MEDIA_DIR=str(HOME/"media"),
                      CYBERSTUDIO_NODE_MODULES=str(RT/"node/node_modules"),
                      NODE_PATH=str(RT/"node/node_modules"), PLAYWRIGHT_BROWSERS_PATH=str(RT/"browser"),
                      CYBERSTUDIO_CODEX=str(RT/"codex/codex"),
                      SAIBO_METAL_RENDERER=str(RT/"metal/render"),
                      SAIBO_HOME=str(HOME), SAIBO_MAC_VERSION="1.4.0")
    os.environ.setdefault("CYBERSTUDIO_MODEL", "auto")
    os.environ.setdefault("CYBERSTUDIO_EFFORT", "high")
    paths = [str(WORK), str(TABLET)]
    os.environ["PYTHONPATH"] = os.pathsep.join(paths)
    sys.path[:0] = paths
    import mac_media
    programs = [RT/"python/bin", RT/"node/bin", RT/"codex", mac_media.BIN,
                "/usr/bin", "/bin", "/usr/sbin", "/sbin",
                "/Applications/Blender.app/Contents/MacOS",
                Path.home()/"Applications/Blender.app/Contents/MacOS",
                Path.home()/".local/bin", "/opt/homebrew/bin", "/usr/local/bin"]
    os.environ["PATH"] = os.pathsep.join(map(str, programs))
    mac_media.ready()


if __name__ == "__main__":
    configure()
    import server
    import first_run
    if sys.argv[1:] == ["--verify"]:
        first_run.self_test()
    elif sys.argv[1:] == ["--verify-media"]:
        first_run.ensure_video()
        print("Verified FFmpeg, ffprobe, libx264, libx265 and zscale.")
    elif sys.argv[1:] == ["--verify-render"]:
        runpy.run_path(str(ROOT/"tests/windows_render.py"), run_name="__main__")
    else:
        sys.argv[1:] = ["--data",str(HOME/"jobs"),"--export",str(HOME/"exports"),*sys.argv[1:]]
        server.main(first_run)
