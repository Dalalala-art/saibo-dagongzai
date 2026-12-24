"""Detect abrupt internal cuts in selected insert footage, without touching output pixels."""
from operator import sub
from statistics import median
import subprocess as sp

from doctor_inserts import MIN_VISIBLE, insert_frame_ids, frames_for, picture_times


def _frames(file, item, fps, count):
    # Match doctor_render.decode's seek and local frame clock. Downsample only this
    # diagnostic stream; suppress edge graphics, credits and burned-in subtitles.
    args = ['ffmpeg', '-v', 'error', '-nostdin', '-xerror', '-threads', '2',
            '-filter_threads', '1', '-protocol_whitelist', 'file,pipe']
    if item.get('offset'):
        args += ['-ss', str(item['offset'])]
    vf = [f'fps={fps:.10f}:round=up']
    if item.get('crop'):
        x, y, w, h = item['crop']
        vf.append(f'crop={w}:{h}:{x}:{y}:exact=1')
    vf += ['scale=64:40:flags=area', 'format=rgb24', 'crop=56:26:4:4']
    if file.suffix.lower()=='.gif':
        args += ['-ignore_loop','1']
    args += ['-i',str(file),'-an', '-vf', ','.join(vf), '-frames:v', str(count),
             '-threads', '1', '-f', 'rawvideo', 'pipe:1']
    size = 56 * 26 * 3
    with sp.Popen(args, stdout=sp.PIPE, stderr=sp.DEVNULL) as proc:
        try:
            for _ in range(count):
                data = proc.stdout.read(size)
                if len(data) != size:
                    raise ValueError('素材解码不完整，请核对裁切、入点和选段时长')
                yield data
            if proc.wait():
                raise ValueError('素材解码失败，请核对本地文件和选段')
        finally:
            if proc.poll() is None:
                proc.kill()


def _change(a, b):
    # Large area and an isolated spike are both needed. Rapid motion can have
    # high mean frame differences for a whole run without changing shots.
    diff = bytes(map(abs, map(sub, a, b)))
    mean = sum(diff) / len(diff)
    if mean < 25:
        return mean, False
    pixels = len(diff) // 3
    changed = sum(r+g+b > 75 for r,g,b in zip(diff[::3], diff[1::3], diff[2::3]))
    return mean, changed >= pixels * .30


def _cuts(changes, fps):
    window = max(3, round(fps * .2))
    for i, (index, score, broad) in enumerate(changes):
        if not broad:
            continue
        near = changes[max(0, i-window):i] + changes[i+1:i+window+1]
        if not near or score >= 2.25 * median(c[1] for c in near) + 5:
            yield index, score


def scan(folder, plan, clock, spans):
    """Check all videos. Only uninterrupted continuations share a span.
    Scene boundaries come from the visible selected frames, not container time.
    """
    from doctor_edit import VIDEO, media_path
    times = picture_times(clock)
    edges = clock.pts + [clock.duration]
    fps = plan['fps']
    videos, cuts = 0, []
    for span in spans:
        changes = []
        previous = None
        first = stop = None
        for ref in span['refs']:
            j, k = map(int, ref.split('.'))
            shot = plan['shots'][j-1]
            item = shot['items'][k-1]
            file = media_path(folder, item)
            if file.suffix.lower() not in VIDEO:
                continue
            visible = frames_for(times, item.get('at', shot['start']), shot['end'])
            if not visible:
                raise ValueError(f'素材 {ref} 没有落到保留画面，请校对入点')
            if first is None:
                first = visible.start
            stop = visible.stop
            videos += 1
            # Same mapping as compose(), including repeated/skipped indices on VFR.
            ids = insert_frame_ids(shot, plan, clock, times, visible)
            i = visible.start
            count = ids[-1] + 1
            try:
                for n, frame in enumerate(_frames(file, item, fps, count)):
                    while i < stop and ids[i-visible.start] == n:
                        if previous is not None:
                            changes.append((i, *_change(previous, frame)))
                        previous = frame
                        i += 1
            except (ValueError, OSError, sp.SubprocessError) as exc:
                raise ValueError(f'素材 {ref}「{item["cue"]}」闪切检查失败，请核对选段。{exc}') from exc
            if i != stop:
                raise ValueError(f'素材 {ref} 选段帧数不足，请校对入点和时长')
        if first is None:
            continue
        bounds = [first]
        for index, score in _cuts(changes, fps):
            bounds.append(index)
            cuts.append(dict(refs=span['refs'], frame=index, at=round(times[index], 6),
                             difference=round(score, 2)))
        bounds.append(stop)
        # A PIP transition may show a flash, but may never count as clear hold.
        for a, b in zip(bounds, bounds[1:]):
            lo, hi = max(a, span['first']), min(b, span['stop'])
            clear = max(0, edges[hi] - edges[lo]) * clock.tick
            if clear < MIN_VISIBLE:
                refs = '、'.join(span['refs'])
                start, end = float(edges[a]*clock.tick), float(edges[b]*clock.tick)
                raise ValueError(
                    f'素材 {refs}「{span["cue"]}」疑似闪切，原片 {times[a]:.3f} 秒附近，'
                    f'成片 {start:.3f}–{end:.3f} 秒共 {b-a} 帧，清楚显示仅 {float(clear):.3f} 秒。'
                    '请逐帧查看素材内部和拼接点，调整选段或换连续镜头，每个独立画面至少清楚显示 1.2 秒。'
                    '非必要可保留医生，勿定格、循环、变速或改原声。')
    return dict(videos=videos, cuts=cuts)
