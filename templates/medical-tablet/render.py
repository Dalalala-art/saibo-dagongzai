"""Render a reviewed medical talking-head project, leaving previous exports recoverable."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
try:
    import fcntl
except ModuleNotFoundError:  # Windows
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "赛博打工崽" / "workbench"))
    try:
        from atlas_kit import win_io as fcntl
    finally:
        sys.path.pop(0)
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def ffmpeg(*args):
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', *map(str,args)], check=True)


def probe(path):
    result = subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)])
    return json.loads(result)


def packaging_timing(video, source):
    # Verify the actual presentation timestamps, including B-frame reordering.
    rate = Fraction(video['avg_frame_rate'])
    if rate <= 0:
        raise ValueError('无法读取粗剪素材的帧率')
    data = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', str(video['index']),
                                   '-show_entries', 'packet=pts', '-of', 'json', str(source)])
    pts = sorted(int(p['pts']) for p in json.loads(data)['packets'])
    tick = Fraction(video['time_base'])
    frame = 1 / rate
    tolerance = min(float(tick), .0011) + .000001
    if not pts or any(abs(float((t-pts[0])*tick-i*frame)) > tolerance for i,t in enumerate(pts)):
        raise ValueError('该粗剪采用可变帧率，请使用按源帧时间戳叠加的工程，以保留原节奏')
    return len(pts), float(rate), float(len(pts)*frame)


def mix_packaging(source, pencil, audio_stream, destination, video_start=0):
    hz = int(audio_stream['sample_rate'])
    samples = round(Fraction(audio_stream['time_base'])*int(audio_stream['duration_ts'])*hz)
    audio_start = float(audio_stream.get('start_time', 0))
    # Position the pen against the first audio sample without moving or filtering the dialogue.
    offset = round((audio_start-video_start)*hz)
    alignment = f',atrim=start_sample={offset}' if offset > 0 else f',adelay={-offset}S:all=1' if offset < 0 else ''
    graph = (f"[1:a]aresample={hz}{alignment},asetpts=PTS-STARTPTS[p];"
             f"[0:a:0]asetpts=PTS-STARTPTS,aresample={hz}:async=1:first_pts=0:min_hard_comp=0.00006[v];"
             f"[v][p]amix=inputs=2:duration=first:normalize=0,apad,atrim=end_sample={samples}[a]")
    ffmpeg('-i',source,'-i',pencil,'-filter_complex',graph,'-map','[a]',
           '-c:a','pcm_f32le','-ar',str(hz),'-ac',str(audio_stream['channels']),destination)
    return samples/hz


def validate(plan, duration):
    ranges = plan['ranges']
    if not ranges:
        raise ValueError('请先在 plan.json 核对原片保留区间')
    previous = 0
    for a, b in ranges:
        if not (previous <= a < b <= duration + .001):
            raise ValueError(f'原片保留区间无效或重叠：{a}–{b}，片长 {duration} 秒')
        previous = b
    previous = 0
    for shot in plan['shots']:
        a, b = shot['start'], shot['end']
        if not (previous <= a < b <= duration+.001):
            raise ValueError(f'速写区间无效或重叠：{a}–{b}')
        previous = b
    if not 0.5 <= plan['speed'] <= 2 or plan['fps'] <= 0 or plan['tail'] < 0:
        raise ValueError('请检查倍速、帧率和结尾时长')


def cameras(source, video, duration, fps, cache, temp):
    camera = cache/'camera'
    signature = {'source':str(source), 'size':source.stat().st_size, 'mtime':source.stat().st_mtime_ns, 'fps':fps, 'format':1}
    stamp = camera/'frames.json'
    if stamp.exists():
        record = json.loads(stamp.read_text())
        if record.get('input') == signature and len(list(camera.glob('*.jpg'))) == record.get('count'):
            return
    if camera.exists() and not stamp.exists():
        raise ValueError(f'相机缓存目录中已有非本模板文件，请使用新的工程目录：{camera}')
    new = temp/'camera'
    new.mkdir()
    # ffmpeg autorotates according to the source display matrix before applying this cover crop.
    filters = [f'fps={fps}:round=up', 'scale=1080:1920:force_original_aspect_ratio=increase:force_divisible_by=2',
               'crop=1080:1920', 'setsar=1']
    if video.get('color_transfer') in {'smpte2084','arib-std-b67'}:
        filters += ['zscale=p=bt709:t=bt709:m=bt709:npl=820', 'format=yuv420p', 'eq=saturation=0.84']
    filters += ['tpad=stop_mode=clone:stop=2']
    ffmpeg('-i',source,'-map',f"0:{video['index']}",'-an','-vf',','.join(filters),'-q:v','3','-start_number','0', new/'%06d.jpg')
    count = len(list(new.glob('*.jpg')))
    if count < max(1, math.floor(duration*fps)):
        raise ValueError(f'视频解码未达到原片长度，仅得到 {count} 帧')
    (new/'frames.json').write_text(json.dumps({'input':signature,'count':count}))
    if camera.exists():
        camera.rename(temp/'old-camera')
    new.rename(camera)


def retained(track, ranges, label):
    chains = []
    for index, (a,b) in enumerate(ranges):
        chains.append(f'[{track}:a:0]atrim=start={a}:end={b},asetpts=PTS-STARTPTS,'
                      f'afade=t=in:d=0.004,afade=t=out:st={max(0,b-a-.007):.7f}:d=0.007[{label}{index}]')
    pieces = ''.join(f'[{label}{i}]' for i in range(len(ranges)))
    chains.append(f'{pieces}concat=n={len(ranges)}:v=0:a=1[{label}]')
    return ';'.join(chains)


def mix(source, pencil, plan, work, body, total):
    rate, fps = plan['speed'], plan['fps']
    body_samples, total_samples = round(body*48000/fps), round(total*48000/fps)
    voice = work/'voice.wav'
    ffmpeg('-i', source, '-filter_complex', retained(0,plan['ranges'],'voice'), '-map','[voice]',
           '-c:a','pcm_s24le','-ar','48000','-ac','2',voice)
    # Adjust to the new microphone's level before mixing the accepted pencil.
    measure = subprocess.run(['ffmpeg','-hide_banner','-nostdin','-i',str(voice),'-af',
                              'highpass=f=60,loudnorm=I=-18:print_format=json','-f','null','-'],
                             stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,check=True)
    levels = json.loads(measure.stderr[measure.stderr.rfind('{'):measure.stderr.rfind('}')+1])
    level = float(levels['input_i'])
    gain = min(20,max(-20,-18-level)) if math.isfinite(level) else 0
    graph = ';'.join([retained(1,plan['ranges'],'p'),
                      f'[0:a]highpass=f=60,volume={gain:.2f}dB,alimiter=limit=0.88:level=0:latency=1[v]',
                      '[v][p]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.88:level=0:latency=1,'
                      f'atempo={rate},volume=-0.9dB,aresample=48000,apad,atrim=end_sample={body_samples},'
                      f'afade=t=out:st={max(0,body/fps-.00833):.7f}:d=0.00833,apad,atrim=end_sample={total_samples}[a]'])
    ffmpeg('-i',voice,'-i',pencil,'-filter_complex',graph,'-map','[a]','-c:a','pcm_s24le',work/'audio.wav')


def exact_picture(export, streams, total, fps):
    """Accept stream copy only when every reordered H.264 frame lands on the project clock."""
    video = next(s for s in streams if s['codec_type'] == 'video')
    rate = Fraction(str(fps)).limit_denominator(1000000)
    # FFmpeg may identify Lemo's full-range 4:2:0 JPEG input as yuvj420p with a PC range flag.
    if (video['codec_name'] != 'h264' or video['pix_fmt'] not in ('yuv420p', 'yuvj420p')
            or (video['pix_fmt'] == 'yuvj420p' and video.get('color_range') != 'pc')
            or (video['width'], video['height']) != (1080, 1920)
            or int(video['nb_frames']) != total or Fraction(video['avg_frame_rate']) != rate):
        return False
    step = 1 / rate / Fraction(video['time_base'])
    if step.denominator != 1 or int(video['duration_ts']) != total * step:
        return False
    data = subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
                                    '-show_entries','packet=pts,dts','-of','json',str(export)])
    packets = json.loads(data)['packets']
    if len(packets) != total:
        return False
    pts = sorted(int(p['pts']) for p in packets)
    dts = [int(p['dts']) for p in packets]
    return (all(t == i * step.numerator for i, t in enumerate(pts))
            and all(a < b for a, b in zip(dts, dts[1:])))


def mux(picture, audio, export, title, audio_offset, audio_rate, mux_timing, total, fps,
        expected_audio, packaging):
    inputs = ['-i',picture,*audio_offset,'-i',audio,'-map','0:v:0','-map','1:a:0','-metadata','title='+title]
    outputs = ['-c:a','aac','-ar',str(audio_rate),'-b:a','192k',*mux_timing,'-movflags','+faststart',export]
    tolerance = 1.5/audio_rate if packaging else .03
    if os.environ.get('MEDICAL_WORKBENCH') == '1':
        # Lemo has already encoded the full-resolution picture at CRF 14. Avoid another lossy pass.
        try:
            ffmpeg(*inputs,'-c:v','copy',*outputs)
            streams = probe(export)['streams']
            a = next(s for s in streams if s['codec_type'] == 'audio')
            if (abs(float(a['duration'])-expected_audio) <= tolerance
                    and exact_picture(export, streams, total, fps)):
                print('已复用合成画面，逐帧时码检查通过。', flush=True)
                return
        except (subprocess.CalledProcessError, ValueError, KeyError, StopIteration, ZeroDivisionError):
            pass
        print('无法确认合成画面的编码或时码，按原流程重新封装。', flush=True)
    ffmpeg(*inputs,'-c:v','libx264','-preset','fast','-crf','19','-pix_fmt','yuv420p',*outputs)
    streams = probe(export)['streams']
    v, a = (next(s for s in streams if s['codec_type']==kind) for kind in ('video','audio'))
    if int(v['nb_frames'])!=total or (v['width'],v['height'])!=(1080,1920) or abs(float(a['duration'])-expected_audio)>tolerance:
        raise ValueError(f'输出画面或音轨时长与工程不符：目标 {total} 帧，请复核时间线')


def render(project, workers):
    metadata = json.loads((project/'project.json').read_text())
    plan = json.loads((project/'plan.json').read_text())
    source = Path(metadata['source']).expanduser().resolve(strict=True)
    renderer = Path(os.environ.get('LEMO_ROOT',Path.home()/'lemo-opuscar'))/'core/render/video.mjs'
    if not renderer.is_file():
        raise FileNotFoundError(f'找不到本地 Lemo 渲染器：{renderer}')
    output = project/'output.mp4'
    if output.exists() and output.samefile(source):
        raise ValueError('原片和输出指向同一文件，请新建独立项目目录')
    expected = metadata.get('sourceSha256')
    if expected:
        digest = hashlib.sha256()
        with source.open('rb') as raw:
            for block in iter(lambda: raw.read(4*1024*1024), b''):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise ValueError('原片已被同路径的新文件替换，请重新转写并核对剪辑区间')
    details = probe(source)
    video = next(s for s in details['streams'] if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic'))
    audio_stream = next((s for s in details['streams'] if s['codec_type']=='audio'), None)
    if not audio_stream:
        raise ValueError('原片没有音轨，无法制作口播')
    stream_duration = video.get('duration')
    duration = float(details['format']['duration'] if stream_duration in (None, 'N/A') else stream_duration)
    validate(plan,duration)
    fps = plan['fps']
    body = math.ceil(sum(b-a for a,b in plan['ranges'])/plan['speed']*fps - 1e-8)
    total = body + round(plan['tail']*fps)
    packaging = plan.get('packagingOnly', False)
    if packaging:
        frames, source_rate, source_duration = packaging_timing(video, source)
        ranges = plan['ranges']
        if (plan['speed'] != 1 or plan['tail'] != 0 or abs(fps-source_rate) > 1e-7 or
                len(ranges) != 1 or ranges[0][0] != 0 or abs(ranges[0][1]-source_duration) > 1e-8):
            raise ValueError('只包装模式要求保留原速、完整原片和原有片尾。请复核 plan.json')
        body = total = frames
    cache = project/'cache'
    cache.mkdir(exist_ok=True)
    with (cache/'render.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(dir=cache,prefix='render-') as directory:
            work = Path(directory)
            def prepare_audio():
                pencil = work/'pencil.wav'
                runtime = Path(sys.executable)
                interpreter = os.environ.get('PENCIL_PYTHON') or (str(runtime) if runtime.exists() else sys.executable)
                subprocess.run([interpreter,str(Path(__file__).with_name('pencil.py')),str(project),str(pencil)],check=True)
                if packaging:
                    audio_rate = int(audio_stream['sample_rate'])
                    video_start = float(video.get('start_time',0))
                    expected_audio = mix_packaging(source,pencil,audio_stream,work/'audio.wav',video_start)
                    offset = float(audio_stream.get('start_time',0)) - video_start
                    audio_offset = ['-itsoffset',str(offset)] if offset else []
                    return audio_rate, audio_offset, ['-movie_timescale', str(audio_rate)], expected_audio
                mix(source,pencil,plan,work,body,total)
                return 48000, [], [], total/fps

            if os.environ.get('MEDICAL_WORKBENCH') == '1':
                with ThreadPoolExecutor(max_workers=1) as pool:
                    audio = pool.submit(prepare_audio)
                    cameras(source, video, duration, fps, cache, work)
                    audio_rate, audio_offset, mux_timing, expected_audio = audio.result()
            else:
                cameras(source, video, duration, fps, cache, work)
                audio_rate, audio_offset, mux_timing, expected_audio = prepare_audio()
            picture = work/'picture.mp4'
            subprocess.run(['node',str(renderer),str(project),'--fps',str(fps),'--size','1080x1920',
                            '--workers',str(workers),'--out',str(picture)],check=True)
            export = work/'output.mp4'
            mux(picture, work/'audio.wav', export, str(metadata.get('title',source.stem)),
                audio_offset, audio_rate, mux_timing, total, fps, expected_audio, packaging)
            if output.exists():
                version = 1
                while (project/f'output-v{version}.mp4').exists():
                    version += 1
                os.link(output,project/f'output-v{version}.mp4')
            os.replace(export,output)
            print(f'{output}  ·  {total} 帧，{total/fps:.3f} 秒',flush=True)


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('project',type=Path)
    args.add_argument('--workers',type=int,default=4)
    options = args.parse_args()
    if options.workers < 1:
        args.error('--workers 必须大于 0')
    try:
        render(options.project.resolve(),options.workers)
    except BlockingIOError:
        args.exit(1,'已有正在执行的本工程渲染，请等待其结束。\n')
    except (OSError,ValueError,KeyError,subprocess.CalledProcessError) as error:
        args.exit(1,str(error)+'\n')
