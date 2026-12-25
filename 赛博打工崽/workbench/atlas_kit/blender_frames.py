"""Blender 5.2, one self-contained Cycles project per task.

Blender -b --factory-startup --disable-autoexec arm.blend --python-exit-code 1 \
    -P atlas_kit/blender_frames.py -- --final --size 1440x1080 --samples 14 [--frames 1,36,72]

Declare the actual final settings. No overrides, preview mode or cross-task cache.
Only a successful invocation without --frames verifies the complete sequence.
"""
import argparse
from contextlib import nullcontext
try:
    import fcntl
except ModuleNotFoundError:  # Windows, also run directly from a copied Blender kit
    if __package__:
        from . import win_io as fcntl
    else:
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import win_io as fcntl
        finally:
            sys.path.pop(0)
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import tempfile

import bpy


def require(condition, reason):
    if not condition:
        raise RuntimeError(f"ATLAS_FALLBACK {reason}，请按原工程流程渲染")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_project(scene):
    data, render = bpy.data, scene.render
    require(bpy.app.version >= (5, 2, 0), "需要 Blender 5.2 及以上版本")
    require(bpy.app.background and data.filepath and not data.is_dirty, "需要独立加载已保存的工程")
    require(len(data.scenes) == 1 and scene.camera and not scene.rigidbody_world
            and not (scene.sequence_editor and scene.sequence_editor.strips)
            and not getattr(scene, "compositing_node_group", None), "场景或合成依赖不受支持")
    builtins = Path(bpy.utils.system_resource("DATAFILES")).resolve()
    ocio = builtins / "colormanagement/config.ocio"
    require(Path(os.getenv("OCIO") or ocio).resolve() == ocio, "自定义色彩配置")
    # Blender's clean startup file can retain a reference to its own grease-pencil brushes.
    external = [p for p in bpy.utils.blend_paths(absolute=True, packed=False)
                if Path(p).resolve().parent != builtins / "assets/brushes"]
    require(not (external or data.libraries or data.texts or data.cache_files or data.movieclips or data.volumes),
            "存在外部文件、脚本、链接库或缓存")
    for image in data.images:
        require(image.source in {"GENERATED", "VIEWER"} or
                (image.source == "FILE" and image.packed_file), f"未打包或动态纹理 {image.name}")
    for item in data.all_ids:
        for block in (item, getattr(item, "node_tree", None)):
            animation = getattr(block, "animation_data", None)
            require(not animation or not animation.drivers, f"{item.name} 含驱动")
            require(not any(n.type == "SCRIPT" for n in getattr(block, "nodes", ())),
                    f"{item.name} 含脚本节点")
    unsupported = {"CLOTH", "DYNAMIC_PAINT", "FLUID", "MESH_CACHE", "MESH_SEQUENCE_CACHE",
                   "NODES", "OCEAN", "PARTICLE_SYSTEM", "SOFT_BODY"}
    for obj in data.objects:
        require(not any(m.type in unsupported for m in obj.modifiers), f"{obj.name} 可能依赖模拟或缓存")
    require(render.engine == "CYCLES" and render.image_settings.file_format == "PNG"
            and not (render.use_multiview or render.use_border or render.use_stamp)
            and scene.frame_step == 1 and scene.frame_start >= 1, "需要从正帧开始的逐帧单视图 Cycles PNG")
    return digest(ocio)


def devices(scene, doctor=False):
    if scene.cycles.device == "CPU":
        return ["CPU", platform.machine()]
    prefs = bpy.context.preferences.addons["cycles"].preferences
    if sys.platform == "win32":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from macro import windows_gpu
        finally:
            sys.path.pop(0)
        backend = windows_gpu(prefs)
        require(backend, "本期保存的是 GPU 工程，本机未检测到匹配的 Cycles 加速设备")
        return [backend, *(d.id for d in prefs.devices if d.use)]
    # The .blend stores GPU/CPU, not preferences. A factory startup can lose
    # the Metal selection made by apply_macro. Never change the project to CPU.
    if doctor and prefs.compute_device_type != "METAL":
        try:
            prefs.compute_device_type = "METAL"
        except (TypeError, RuntimeError):
            require(False, "本机不能启用工程所需的 Metal")
    require(prefs.compute_device_type == "METAL", "GPU 工程需要本机 Metal")
    prefs.refresh_devices()
    for device in prefs.devices:
        device.use = device.type == "METAL"
    selected = [d.id for d in prefs.devices if d.use]
    require(selected, "没有可用的 Metal 设备")
    return selected


def check_quality(scene, args):
    r = scene.render
    require(args.size == f"{r.resolution_x}x{r.resolution_y}" and r.resolution_percentage == 100
            and min(r.resolution_x, r.resolution_y) >= 1080 and scene.cycles.samples == args.samples
            and not scene.cycles.time_limit and not r.use_simplify, "与声明的正式质量不符或启用了限时、简化")


def verified(path, record, source, frame):
    if not path.is_file() or path.is_symlink() or not record.is_file() or record.is_symlink():
        return False
    try:
        old = json.loads(record.read_text(encoding="utf-8"))
        return (isinstance(old, dict) and old.get("source") == source
                and old.get("frame") == frame and old.get("sha256") == digest(path))
    except (OSError, ValueError):
        return False


def render_frame(scene, temp, target, record, source, frame):
    png = temp / target.name
    scene.render.filepath = str(png)
    if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
        raise RuntimeError(f"渲染中断，未登记第 {frame} 帧")
    # Force the Blender image decoder to read the new PNG before publishing it.
    image = bpy.data.images.load(str(png), check_existing=False)
    try:
        if (not len(image.pixels) or not image.has_data
                or f"{image.size[0]}x{image.size[1]}" != source["size"]):
            raise RuntimeError(f"输出无法解码或尺寸错误，未登记第 {frame} 帧")
    finally:
        bpy.data.images.remove(image)
    receipt = temp / record.name
    receipt.write_text(json.dumps(dict(source=source, frame=frame, sha256=digest(png))), encoding="utf-8")
    png.replace(target)
    receipt.replace(record)


def batch_context(total):
    kit = Path(__file__).resolve().parent
    marker = kit / "doctor.json"
    if not marker.exists() and not marker.is_symlink():
        return nullcontext(None)
    sys.path.insert(0, str(kit))
    try:
        from doctor_batch import doctor_batch
    finally:
        sys.path.pop(0)
    return doctor_batch(total)


def identity(blend):
    info = blend.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def main():
    flags, args = sys.argv[:sys.argv.index("--")], sys.argv[sys.argv.index("--") + 1:]
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--final", required=True, action="store_true")
    parser.add_argument("--size", required=True)
    parser.add_argument("--samples", required=True, type=int)
    parser.add_argument("--frames", help="正式质量选帧，例如 1,36,72。省略时核验完整序列")
    args = parser.parse_args(args)
    require("--factory-startup" in flags and "--disable-autoexec" in flags
            and flags.count("-P") == 1 and not {"--python", "--python-expr", "-y", "--enable-autoexec"}.intersection(flags),
            "请使用脚本顶部的独立后台启动命令")
    scene = bpy.context.scene
    full = range(scene.frame_start, scene.frame_end + 1)
    frames = full if args.frames is None else sorted(set(map(int, args.frames.split(","))))
    require(frames and all(f in full for f in frames), "帧号超出工程范围")
    require(bpy.data.filepath, "需要独立加载已保存的工程")
    blend = Path(bpy.data.filepath).resolve(strict=True)
    initial = identity(blend)
    with batch_context(len(frames)) as batch:
        reused = render_batch(scene, blend, initial, args, frames, batch, flags)
    print("ATLAS_BATCH", json.dumps(dict(complete=args.frames is None, rendered=len(frames)-reused,
                                         reused=reused, total=len(frames))), flush=True)


def render_batch(scene, blend, initial, args, frames, batch, flags):
    if batch:
        video = Path(__file__).resolve().parent.parent
        require(blend.is_relative_to(video), "仅限本期医生工程")
        require(identity(blend) == initial, "排队期间工程已变动，请重新加载")
    ocio = check_project(scene)
    check_quality(scene, args)
    # The file digest covers all packed data, animation, camera and rendering settings.
    source = dict(blend=str(blend), project=digest(blend), helper=digest(Path(__file__)),
                  blender=bpy.app.version_string, build=bpy.app.build_hash.decode(),
                  system=platform.release(), devices=devices(scene, bool(batch)), scene=scene.name, ocio=ocio,
                  quality="final", size=args.size, samples=args.samples)
    if batch:
        # Keep the render signature across new sessions, never across projects.
        # Nonstandard CLI overrides (before --) cannot inherit another launch's frames.
        source.update(video=str(video), launch=flags, executable=bpy.app.binary_path)
        require(identity(blend) == initial, "读取时工程已变动，请重新加载")
    out = blend.parent / "frames"
    require(not out.is_symlink(), "输出目录不可是符号链接")
    out.mkdir(exist_ok=True)
    previous = scene.render.filepath
    persistent = scene.render.use_persistent_data
    reused = 0
    require(not (out / ".atlas.lock").is_symlink(), "渲染锁不可是符号链接")
    with (out / ".atlas.lock").open("ab") as lock, tempfile.TemporaryDirectory(dir=out, prefix=".batch-") as temp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            if batch:
                scene.render.use_persistent_data = True
            for frame in frames:
                target = out / f"f{frame:04d}.png"
                record = out / f".{target.stem}.json"
                hit = verified(target, record, source, frame)
                # Only the same validated final render can skip dependency-graph
                # evaluation. Every new frame must still pass the quality gate.
                if not batch or not hit:
                    scene.frame_set(frame)
                    check_quality(scene, args)
                if hit:
                    reused += 1
                else:
                    render_frame(scene, Path(temp), target, record, source, frame)
                if identity(blend) != initial:
                    raise RuntimeError("工程在渲染中有变动，请重新加载工程并核验整段")
                if batch:
                    batch.frame(reused=hit)
                print("ATLAS_FRAME", frame, "reused" if hit else "rendered", flush=True)
        finally:
            scene.render.filepath = previous
            if batch:
                scene.render.use_persistent_data = persistent
    return reused


if __name__ == "__main__":
    main()
