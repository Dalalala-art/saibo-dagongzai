"""Cycles starting point from the approved seven-second close-up.

Use in an isolated Blender process while building the current scene. Does not save
preferences, open a reference file, change the shot's composition or render it.
"""

import sys

REFERENCE_VERSION = "acne-press-20261221"
SAMPLES = 20
PATH_SETTINGS = {
    "use_denoising": True, "use_adaptive_sampling": False,
    "use_animated_seed": False, "seed": 29, "sample_clamp_indirect": 4.0,
    "max_bounces": 5, "diffuse_bounces": 2, "glossy_bounces": 2,
    "transmission_bounces": 3, "transparent_max_bounces": 14, "time_limit": 0.0,
}
VIEW_SETTINGS = {
    "view_transform": "AgX", "look": "AgX - Medium High Contrast",
    "exposure": 0.14, "gamma": 1.0,
}


def windows_gpu(prefs):
    """Select a hardware backend in the current Blender process only."""
    for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
        try:
            prefs.compute_device_type = backend
            prefs.refresh_devices()
        except (TypeError, RuntimeError):
            continue
        if any(device.type == backend for device in prefs.devices):
            for device in prefs.devices:
                device.use = device.type == backend
            return backend
    return None


def apply_macro(scene, *, samples=SAMPLES, metal=True):
    """Set image quality only. Preserve the job's timing, camera, dimensions and alpha."""
    import bpy
    if not bpy.app.background:
        raise RuntimeError("请从独立的 Blender 后台进程设置渲染参数")
    if type(samples) is not int or samples < SAMPLES:
        raise ValueError("正式微距工程至少使用试片的 20 次采样")
    scene.render.engine = "CYCLES"
    scene.render.resolution_percentage = 100
    scene.render.use_simplify = False
    scene.render.use_persistent_data = True
    scene.cycles.samples = samples
    for name, value in PATH_SETTINGS.items():
        setattr(scene.cycles, name, value)
    for name, value in VIEW_SETTINGS.items():
        setattr(scene.view_settings, name, value)
    backend = "CPU"
    if metal and sys.platform == "win32":
        backend = windows_gpu(bpy.context.preferences.addons["cycles"].preferences) or "CPU"
    elif metal:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        try:
            prefs.compute_device_type = "METAL"
            prefs.get_devices()
        except (TypeError, RuntimeError):
            pass  # Metal is optional. Keep the same sampling and colour settings on CPU.
        else:
            if any(d.type == "METAL" for d in prefs.devices):
                for device in prefs.devices:
                    device.use = device.type == "METAL"
                backend = "METAL"
    scene.cycles.device = "CPU" if backend == "CPU" else "GPU"
    return {"profile": REFERENCE_VERSION, "renderer": "CYCLES",
            "device": backend, "samples": scene.cycles.samples}
