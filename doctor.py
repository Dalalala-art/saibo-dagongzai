#!/usr/bin/env python3
"""Local checks only. No installation, account access, browser or model launch."""
import argparse
import importlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "赛博打工崽" / "workbench"
TEMPLATE = ROOT / "templates" / "medical-tablet"
CLI = "*/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"


def executable(path):
    return path.is_file() and os.access(path, os.X_OK)


def output(*args):
    try:
        return subprocess.run(args, cwd=ROOT, check=True, text=True, capture_output=True,
                              timeout=15).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def importable(module):
    try:
        importlib.import_module(module)
        return True
    except (ImportError, OSError, RuntimeError):
        return False


def playwright_ready():
    # Headless Playwright uses a separate binary of the same Chromium revision.
    path = output("node", "-p", "require('playwright').chromium.executablePath()")
    if not path:
        return False
    for directory in Path(path).parents:
        if directory.name.startswith("chromium-"):
            shell = directory.with_name(directory.name.replace("chromium-", "chromium_headless_shell-", 1))
            return any(executable(p) for p in shell.glob("*/chrome-headless-shell")) or any(
                executable(p) for p in shell.glob("*/headless_shell"))
    return False


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    os.environ.setdefault("NODE_PATH", str(os.getenv("CYBERSTUDIO_NODE_MODULES", ROOT/"node_modules")))
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.dont_write_bytecode = True
    missing = []

    def check(name, ok, remedy="", optional=False):
        status = "通过" if ok else ("可选" if optional else "缺少")
        print(f"[{status}] {name}" + (f"  {remedy}" if not ok and remedy else ""), flush=True)
        if not ok and not optional:
            missing.append(name)

    version = platform.mac_ver()[0].split(".")[0]
    check("macOS 13+", sys.platform == "darwin" and int(version or 0) >= 13)
    check("Python 3.11+", sys.version_info >= (3, 11), "设置 CYBERSTUDIO_PYTHON")
    check("NumPy", importable("numpy"))
    check("Pillow", importable("PIL.Image") and hasattr(sys.modules["PIL.Image"], "Resampling"),
          "桌面图标需要 Pillow 9.1+")
    check("本地沙箱", executable(Path("/usr/bin/sandbox-exec")))
    check("Codex CLI", shutil.which("codex") or any(executable(p) for p in Path("/Applications").glob(CLI)),
          "请准备已登录的 Codex CLI")
    encoders = output("ffmpeg", "-hide_banner", "-encoders")
    filters = output("ffmpeg", "-hide_banner", "-filters")
    check("FFmpeg 和 FFprobe", encoders and output("ffprobe", "-version"))
    check("H.264 / HEVC 编码", {"libx264", "libx265"} <= set(encoders.split()))
    check("zscale 色彩转换", "zscale" in filters.split())
    check("Node.js", output("node", "--version"))
    check("Playwright Chromium 无头浏览器", playwright_ready(),
          "检查 playwright、匹配的 Chromium 和 PLAYWRIGHT_BROWSERS_PATH")
    check("字幕字体", (TEMPLATE/"visual/speech.woff").is_file())

    if (TEMPLATE / "start.py").is_file():
        sys.path.insert(0, str(TEMPLATE))
        import start
        for name, probe, help_text in (
            ("本地转写引擎", start.whisper_python, "设置 MEDICAL_ASR_PYTHON"),
            ("本地转写模型", start.whisper_model, "设置 MEDICAL_ASR_MODEL")):
            try:
                found = probe()
            except (OSError, subprocess.SubprocessError):
                found = False
            check(name, found, help_text)
    else:
        check("转写模板", False, "请恢复 templates/medical-tablet/start.py")

    check("取景分析器", executable(TEMPLATE/"doctor_camera/observe"), "运行 ./start.sh --build")
    check("桌面应用", executable(WORK/"赛博打工崽.app/Contents/MacOS/CyberStudio"),
          "浏览器版可跳过桌面应用", optional=True)
    check("Blender", shutil.which("blender") or executable(Path("/Applications/Blender.app/Contents/MacOS/Blender")),
          "三维图谱渲染需要 Blender 5.2+", optional=True)
    print("此检查仅核对本地依赖，不验证账号、模型权限、素材许可或实际渲染。")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
