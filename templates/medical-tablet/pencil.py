"""Synthesize the approved tablet's dry pencil, from this project's visible marks."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import wave

import numpy as np

SAMPLE_RATE = 48000


def load_pages(project):
    if os.environ.get("MEDICAL_PENCIL_DATA_ONLY") == "1":
        data = project / "pencil-pages.json"
        if data.is_symlink() or not data.is_file():
            raise ValueError("缺少笔触时间数据 pencil-pages.json，请从已完成的动画补齐")
        pages = json.loads(data.read_text())
        return {page["id"]: page for page in pages}
    script = """global.window = {};
        require(require('path').resolve('pages.js'));
        process.stdout.write(JSON.stringify(window.pages));"""
    pages = json.loads(subprocess.check_output(['node', '-e', script], cwd=project))
    return {page['id']: page for page in pages}


def pencil(project, destination):
    plan = json.loads((project / 'plan.json').read_text())
    pages = load_pages(project) if plan["shots"] else {}
    sample_count = math.ceil(plan['ranges'][-1][1] * SAMPLE_RATE)
    rng = np.random.default_rng(57004)

    def tone(n, low, high):
        noise = rng.normal(size=n)
        freq = np.fft.rfftfreq(n, 1 / SAMPLE_RATE)
        spectrum = np.fft.rfft(noise) * (1 - np.exp(-(freq / low)**2)) * np.exp(-(freq / high)**2)
        out = np.fft.irfft(spectrum, n=n)
        return out / max(.1, np.std(out))

    # Only the current shot needs an audio buffer. Blank source intervals are streamed as silence.
    with wave.open(str(destination), 'wb') as output:
        output.setparams((2, 2, SAMPLE_RATE, sample_count, 'NONE', 'not compressed'))
        cursor = 0
        silence = bytes(SAMPLE_RATE * 4)
        def write_gap(end):
            nonlocal cursor
            while cursor < end:
                n = min(SAMPLE_RATE, end - cursor)
                output.writeframesraw(silence[:4*n])
                cursor += n

        for shot in plan['shots']:
            a = max(0, round(shot['start'] * SAMPLE_RATE))
            b = min(sample_count, round(shot['end'] * SAMPLE_RATE))
            if b <= a:
                continue
            page = pages[shot['page']]
            write_gap(a)
            stereo = np.zeros((b-a, 2), np.float32)
            def add(start, signal, pan):
                at = round(start*SAMPLE_RATE)
                left, right = max(a, at), min(b, at+len(signal))
                if right > left:
                    stereo[left-a:right-a] += signal[left-at:right-at,None] * np.array([1-pan, 1+pan])

            for mark in page['marks']:
                start = page['start'] + mark['t']
                duration = mark.get('dur', .4)
                n = round(duration*SAMPLE_RATE)
                if n < 2 or start >= shot['end'] or start+duration <= shot['start']:
                    continue
                x = np.arange(n)/SAMPLE_RATE
                phase = rng.uniform(0, 2*np.pi)
                edges = np.clip(np.minimum(x/.015, (duration-x)/.030), 0, 1)
                pan = .12*np.sin(.67*start)
                if mark['kind'] == 'fill':
                    sound = tone(n,420,2450)*(.16+.84*abs(np.sin(2*np.pi*6.2*x+phase))**1.2)*.021
                else:
                    speed = 7.3 if mark['kind'] == 'text' else rng.uniform(1.6,4.2)
                    rhythm = (.32+.68*(.5+.5*np.sin(2*np.pi*speed*x+phase))**1.2)*(.72+.28*np.sin(2*np.pi*19.7*x+phase)**2)
                    sound = tone(n,830,4400)*rhythm*(.010 if mark.get('w',3)<2 else .017)
                    tx = np.arange(round(.014*SAMPLE_RATE))/SAMPLE_RATE
                    tick = (.7*np.sin(2*np.pi*1230*tx)+.3*tone(len(tx),1400,4800))*np.exp(-tx/.0017)
                    add(start, tick*.024, pan)
                add(start, sound*edges, pan)
            # 0.78 is the accepted mix coefficient after the requested pencil reduction.
            t = np.arange(b-a)/SAMPLE_RATE
            enter = max(.001, shot.get('enter',.45)*plan['speed'])
            leave = max(.001, shot.get('leave',.40)*plan['speed'])
            envelope = np.clip(np.minimum(t/enter, ((b-a)/SAMPLE_RATE-t)/leave),0,1)
            stereo *= (.78*envelope[:,None])
            output.writeframesraw((np.clip(stereo,-1,1)*32767).astype('<i2').tobytes())
            cursor = b
        write_gap(sample_count)


if __name__ == '__main__':
    pencil(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
