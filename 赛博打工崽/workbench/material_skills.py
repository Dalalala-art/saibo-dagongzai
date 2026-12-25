"""Load the installed material instructions for this job, without global Skill lookup."""
import os
from pathlib import Path
import shlex
import shutil

ROOT = Path(__file__).resolve().parent
LIB = ROOT / "skills"
TEMPLATES = ROOT.parents[1] / "templates"
DRAW = ("colored-pencil", "crayon-book", "paper-popup", "tablet")
ATLAS = TEMPLATES / "medical-atlas-3d"


def _required(path):
    if not path.is_file() or not path.stat().st_size or path.resolve() != path:
        raise ValueError(f"内置素材组件缺失或路径异常，请修复安装后重试。{path.name}")
    return path


def _skill(key):
    path = _required(LIB / ("saibo-" + key) / "SKILL.md")
    body = path.read_text(encoding="utf-8").split("\n---\n", 1)
    if len(body) != 2 or "name: saibo-" + key + "\n" not in body[0] or not body[1].strip():
        raise ValueError(f"内置素材说明不完整，请修复 {path.parent.name}")
    return f"工作台内置 {path}，已载入本期适用内容。\n{body[1].strip()}"


def brief(job, style):
    """Resolve by stable catalog ID. New task labels and paths never control imports."""
    if job.get("mode") == "rough":
        return ""
    key = style["id"]
    doctor = job["mode"] in ("fine", "packaging")
    sections = []
    if key in DRAW:
        renderer = _required(LIB / "render.cjs")
        spec = _required(LIB / "绘制接口.md")
        if key == "tablet":
            _required(TEMPLATES / "medical-tablet/visual/tablet.js")
        node = shutil.which("node") or "node"
        target = "assets/shot.mp4" if doctor else "shot.mp4"
        command = [node, str(renderer), "shot.json", target]
        cli = ("& " + " ".join("'" + part.replace("'", "''") + "'" for part in command)
               if os.name == "nt" else shlex.join(command))
        sections += [_skill(key), f"绘制接口 {spec}。按本期动作编写 shot.json，style 固定为 {key}。"
                     f"制作阶段可在本期目录执行 {cli} 。保留可编辑分镜和试渲记录。"
                     "该命令只渲染指定镜头，不替代逐镜编导、医学核实或成片复看。"
                     "需要更复杂的动作时用本期自编工程。没有外置画风库也能使用内置工具。"]
        sections.append("插片静音，在本期 assets 中保存并写入 shots，交由工作台合成，勿覆盖成片。"
                        if doctor else "按指定画幅重排构图，制作全屏无字无声视频，核对全片后交付 output.mp4。")
    elif key == "medical-atlas":
        # runner.atlas_brief and script_video.visual_direction already embed this Skill.
        for name in ("SKILL.md", "references/production.md", "references/anatomy.md",
                     "references/assets.md", "scripts/review_video.py", "scripts/tissue_review.py"):
            _required(ATLAS / name)
        for name in ("atlas_assets.py", "atlas_kit/macro.py", "atlas_kit/blender_frames.py"):
            _required(ROOT / name)
        sections.append(f"已接入内置三维 Skill {ATLAS / 'SKILL.md'}。渲染需另备 Blender，"
                        "缺少软件或合适模型时说明障碍，不擅自安装或换成二维图。")
    elif key != "web-media" or not doctor:
        raise ValueError("请检查该入口可用的素材画风")
    if doctor and job.get("footagePolicy"):
        for name in ("doctor_inserts.py", "doctor_flash.py", "guides/网络选材.md"):
            _required(ROOT / name)
        sections.append(_skill("web-media"))
    if doctor and job.get("editMode") == "mixed":
        _required(TEMPLATES / "medical-tablet/doctor_camera/mixed.py")
        sections.append(_skill("mixed"))
    return "\n".join(sections)
