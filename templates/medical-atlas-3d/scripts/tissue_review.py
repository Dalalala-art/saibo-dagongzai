#!/usr/bin/env python3
"""从真实试片抽取同一动作的多时相及相邻帧，按组织列出需肉眼核对的问题。"""
import argparse
import hashlib
import html
import json
import math
from pathlib import Path
import subprocess
import sys

QUESTIONS = {
    "心脏": "从流出道能追到哪一条大血管？瓣叶附着、开放、对合与血流是否相符？心表血管是否沿沟随动？",
    "血管": "剖开分叉，管腔有无横隔？沿流线追到末端有无断口、穿壁或穿过闭合面？",
    "皮肤": "去掉毛孔、肤色和阴影贴图后能辨认支撑与真实凹陷吗？转动时皮纹跟着皮肤还是跟着相机？",
    "肺": "前后视角下，分叶、肺门和支气管分支是否对应？呼吸两端的膈面与肺底是否衔接？",
    "肝胆": "管道从哪侧经过、穿入哪里？移开遮挡能否追到同一开口？是否说明所选汇合类型？",
    "肠道": "本段肠壁的外形与内部襞是否相符？吸收示踪点实际停在哪里？",
    "泌尿": "血细胞、滤液和尿液的路径分得开吗？充盈时输尿管和出口有无脱离？",
    "运动系统": "骨端有无穿插？肌腱起止、纤维和受力方向能否连续追踪？已认可镜头是否保持？",
    "其他": "用本次器官指认外形、连接与变化，哪一处最容易被误认？需要什么断面或另一机位证明？",
}

def read_frames(directory):
    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    if not report["ok"] or not report["full_decode"] or report["errors"]:
        raise ValueError("技术复核有错误，先检查 report.json")
    result = []
    for shot in report["samples"]:
        group = shot["frames"]
        center = next(x for x in group if x["offset"] == 0)
        if result and center["index"] <= result[-1][0]["index"]:
            raise ValueError("这些时刻不能区分出三个连续状态，请检查是否落在同一帧")
        result.append((center, group))
    if len(result) < 3:
        raise ValueError("此工具需要起点、变化和结果三个不同时间")
    return report, result

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("video", type=Path)
    p.add_argument("--tissue", choices=QUESTIONS, nargs="+", required=True)
    p.add_argument("--at", required=True, help="同一动作的起点、变化、结果等时刻，秒数逗号分隔")
    p.add_argument("--before", type=Path, help="可选，时码与构图可比的旧片")
    p.add_argument("--out", required=True, type=Path, help="新输出目录")
    a = p.parse_args()
    try:
        points = list(map(float, a.at.split(",")))
        if len(points) < 3 or not all(math.isfinite(t) and t >= 0 for t in points) or any(x >= y for x,y in zip(points,points[1:])):
            raise ValueError("按时间递增给出至少三个有效秒数")
        files = [("current", a.video)]
        if a.before:
            if a.before.samefile(a.video):
                raise ValueError("前后版本不能使用同一文件")
            files.append(("before", a.before))
        for _, src in files:
            if not src.is_file():
                raise ValueError(f"找不到本地视频 {src}")
        a.out.mkdir(parents=True, exist_ok=False)
        log = {"tissues":list(dict.fromkeys(a.tissue)), "human_review":"待核对", "observations":[], "clips":[]}
        cards = []
        for label, src in files:
            folder = a.out / label
            cmd=[sys.executable,str(Path(__file__).with_name("review_video.py")),str(src.resolve()),"--at",a.at,"--out",str(folder)]
            subprocess.run(cmd, check=True, timeout=1800)
            report, rows = read_frames(folder)
            if label == "current":
                first = report
                times = [c["time"] for c,_ in rows]
            else:
                if report["display_aspect"] != first["display_aspect"] or len(rows) != len(times):
                    raise ValueError("两版显示比例或取样点不同，请先核实时码和版本")
                if any(abs(c["time"]-t) > max(1e-4,first["video_duration"]/first["decoded_frames"]+.001) for (c,_),t in zip(rows,times)):
                    raise ValueError("两版关键帧时间偏差超过新版平均一帧，请分别查看")
            digests = []
            group = []
            for center, frames in rows:
                links = []
                for frame in frames:
                    s = frame["file"]
                    fp = folder / s
                    if fp.parent.resolve()!=folder.resolve() or not fp.is_file() or not fp.stat().st_size:
                        raise ValueError("相邻帧缺失")
                    links.append(f'<a href="{label}/{html.escape(s)}">{frame["index"]}</a>')
                file = center["file"]
                digests.append(hashlib.sha256((folder/file).read_bytes()).digest())
                path = label+"/"+html.escape(file)
                group.append(f'<figure><a href="{path}"><img src="{path}" alt="时间 {center["time"]} 秒"></a><figcaption>{center["time"]:.3f} 秒　帧 {" · ".join(links)}</figcaption></figure>')
            if label == "current": current_hashes = digests
            if len(set(digests)) == 1:
                log["observations"].append(label+" 取样中心帧完全相同。请排除静帧、循环同相或取样位置不当。")
            log["clips"].append(dict(version=label,video=src.name,times=[c["time"] for c,_ in rows]))
            heading = "本次试片" if label=="current" else "上次试片"
            cards.append(f'<h2>{heading}　{html.escape(src.name)}</h2><section>{"".join(group)}</section>')
        if len(files)==2 and digests == current_hashes:
            log["observations"].append("前后版本所取画面相同，核实对应镜头是否已重渲。")
        title="结构与动作复核"
        page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>结构与动作复核</title>
<style>body{font:16px/1.7 system-ui;color:#232323;background:#f8f8f6;max-width:1160px;margin:4vw auto;padding:0 4%}h2{font-size:18px;border-top:1px solid #bbb;padding-top:15px}h1{letter-spacing:.04em}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr));gap:1rem}figure{margin:0}img{display:block;width:100%}a{color:inherit}figcaption{color:#666;font-size:14px}b{margin-right:1em}strong{color:#903a21}</style>'''
        page+=f'<h1>{title}</h1><p>待人工核对　·　点击画面看原图，点击帧号看相邻帧。另查同一时相的斜侧或剖面，复看原速动作。</p>'
        for name in log["tissues"]:
            page+=f'<p><b>{name}</b>{QUESTIONS[name]}</p>'
        for warning in log["observations"]:
            page+='<p><strong>'+html.escape(warning)+'</strong></p>'
        page+=''.join(cards)+'<p>此页只核对解码、取样和文件差异。解剖、材质、动作及最终采用情况需另记。</p></html>'
        (a.out/"index.html").write_text(page, encoding="utf-8")
        (a.out/"review.json").write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding="utf-8")
        print(a.out/"index.html")
    except (OSError,ValueError,StopIteration,KeyError,subprocess.SubprocessError) as e:
        p.error(str(e) or "缺少中心帧")
if __name__ == "__main__":
    main()
