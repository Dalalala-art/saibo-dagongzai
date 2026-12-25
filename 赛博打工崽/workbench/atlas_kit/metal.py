"""Run a job's Metal renderer on the current scene. Frame numbers are zero-based."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
FORMATS = {"r16f": 2, "rgba16f": 8, "rgba8": 4}


def validate_scene():
    root = Path.cwd()
    for file in ("scene.metal", "textures.json"):
        if not Path(file).is_file() or Path(file).is_symlink():
            raise ValueError(f"本期工程缺少 {file}")
    used = {5}
    for slot, fmt, w, h, d, filename in json.loads(Path("textures.json").read_text()):
        if type(slot) is not int or slot in used or not 0 <= slot <= 30:
            raise ValueError("纹理槽冲突或编号错误，5 号为中间画面")
        if fmt not in FORMATS or not all(type(i) is int and i > 0 for i in (w, h, d)):
            raise ValueError("纹理格式或尺寸有误")
        path = Path(filename)
        if path.is_absolute() or not path.resolve().is_relative_to(root) or not path.is_file():
            raise ValueError("请将本期使用的纹理存入本期目录")
        if path.stat().st_size != w*h*d*FORMATS[fmt]:
            raise ValueError(f"{filename} 字节数与声明不符")
        used.add(slot)


def produce(args, tmp):
    if os.name == "nt":
        raise ValueError("独立 Metal 渲染仅限 macOS，Windows 请用同质量参数的 Blender Cycles 工程")
    plan = json.loads(Path("plan.json").read_text())
    w, h, fps = plan["width"], plan["height"], plan["fps"]
    frames = plan["seconds"] * fps
    if fps != 24 or not all(type(v) is int and v > 0 for v in (w,h,frames,args.samples)):
        raise ValueError("请检查本期画幅、秒数、帧率及采样")
    selected=sorted(set(args.frames or []))
    first, last = (selected[0],selected[-1]) if selected else args.pilot or (0, frames-1)
    if not 0 <= first <= last < frames:
        raise ValueError("抽帧范围须从零起且在本期时长内")
    validate_scene()
    if "SAIBO_METAL_RENDERER" in os.environ:
        binary = Path(os.environ["SAIBO_METAL_RENDERER"])
        if not binary.is_absolute() or not binary.is_file() or not os.access(binary, os.X_OK):
            raise ValueError("安装包内的 Metal 渲染程序缺失或不可执行，请重新安装工作台")
    else:
        # The source edition still builds the same scene-independent host on demand.
        binary = tmp/"render"
        env = {**os.environ, "TMPDIR":str(tmp), "CLANG_MODULE_CACHE_PATH":str(tmp/"modules")}
        subprocess.run(["clang++", "-std=c++17", "-O3", "-fobjc-arc", "-framework", "Foundation",
                        "-framework", "Metal", str(HERE/"render.mm"), "-o", str(binary)], check=True, env=env)
    cmd = [str(binary), str(w), str(h), str(args.samples), str(first), str(last)]
    if len(selected)>1:
        cmd[4:]=["--frames", *map(str,selected)]
    output = Path("output.mp4")
    movie = tmp/"render.mp4"
    ff = ["ffmpeg", "-v", "error", "-nostdin", "-n", "-filter_threads","2","-f", "rawvideo", "-s", f"{w}x{h}",
          "-framerate", "24", "-pix_fmt", "rgba", "-i", "-", "-an", "-threads", "5"]
    if args.pilot or selected or args.png:
        folder = Path(args.png or "pilot")
        if folder.is_absolute() or not folder.resolve().is_relative_to(Path.cwd()) or folder.is_symlink():
            raise ValueError("请在工程内另选帧目录")
        if folder.exists():
            raise ValueError("帧目录已存在，请为新试样另选目录")
        ff += ["-pix_fmt", "rgb24", "-c:v", "png", "-compression_level", "2",
               "-start_number", "0", str(tmp/"%04d.png")]
    else:
        if output.is_symlink() or (output.exists() and not args.replace):
            raise ValueError("已有输出，请确认返修后使用 --replace。旧版仅在新片通过校验后替换")
        ff += ["-map_metadata","-1","-vf","format=rgb24,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
               "-c:v","libx264","-crf","14","-preset","fast","-color_primaries","bt709",
               "-color_trc","bt709","-colorspace","bt709","-movflags","+faststart"]
        if args.credit:
            ff += ["-metadata", "comment="+args.credit]
        ff += [str(movie)]
    with subprocess.Popen(cmd,stdout=subprocess.PIPE) as render:
        try:
            enc = subprocess.run(ff, stdin=render.stdout)
        finally:
            render.stdout.close()
        if render.wait()!=0 or enc.returncode:
            raise ValueError("渲染或合成未完成，请检查场景和设备并修复或切换备用路径")
    if args.pilot or selected or args.png:
        sequence=tmp/"frames"
        sequence.mkdir()
        for i,frame in enumerate(selected or range(first,last+1)):
            source=tmp/("%04d.png"%i)
            if not source.stat().st_size:
                raise ValueError("缺帧，请复查")
            source.rename(sequence/("%04d.png"%frame))
        folder.parent.mkdir(parents=True,exist_ok=True)
        sequence.rename(folder)
        return
    # Full decode before replacing any previous output. The workbench separately checks the preview.
    subprocess.run(["ffmpeg","-v","error","-nostdin","-xerror","-i",str(movie),"-f","null","-"],check=True)
    info = subprocess.check_output(["ffprobe","-v","error","-show_entries","stream=width,height,nb_frames",
                                    "-of","json",str(movie)])
    if json.loads(info)["streams"] != [dict(width=w,height=h,nb_frames=str(frames))]:
        raise ValueError("成片尺寸或帧数不符")
    os.replace(movie, output)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--samples",type=int,required=True)
    group=p.add_mutually_exclusive_group()
    group.add_argument("--pilot",nargs=2,type=int,metavar=("FIRST","LAST"),help="输出连续试样 PNG，含首尾")
    group.add_argument("--frames",nargs="+",type=int,help="一次输出多个不连续观察点的 PNG")
    p.add_argument("--png",help="指定新的帧目录，保留无损序列，不编码")
    p.add_argument("--credit",help="本期素材署名，写入 MP4 元数据")
    p.add_argument("--replace",action="store_true",help="本期已确认返修改动")
    try:
        with tempfile.TemporaryDirectory(dir=Path.cwd(),prefix=".metal-") as t:
            produce(p.parse_args(),Path(t))
    except (OSError,ValueError,TypeError,KeyError,subprocess.CalledProcessError) as e:
        p.error(str(e))
