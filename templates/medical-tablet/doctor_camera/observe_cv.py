"""Windows camera observations. Local-only geometry, no identity, OCR or downloads.

The input is the upright, reduced RGBA analysis stream, never the frames used
for export. Coordinates and temporal samples follow observe.m. Geometry from
the bundled cascades is approximate. Report weak or missing evidence so the
planner can keep the original composition.
"""
import json
from pathlib import Path
import sys

import cv2
import numpy as np


def cascades():
    def load(name):
        xml = Path(cv2.data.haarcascades) / ('haarcascade_' + name + '.xml')
        # Read through Python so installation under a non-ASCII username works
        # even with OpenCV builds that take narrow filenames on Windows.
        storage = cv2.FileStorage(xml.read_text(encoding='utf-8'),
                                  cv2.FILE_STORAGE_READ | cv2.FILE_STORAGE_MEMORY)
        try:
            cascade = cv2.CascadeClassifier()
            if not cascade.read(storage.getFirstTopLevelNode()) or cascade.empty():
                raise ValueError(f'取景分析器无法读取 {xml.name}')
            return cascade
        finally:
            storage.release()
    return load('frontalface_default'), load('eye_tree_eyeglasses')


def movement(gray, previous):
    grid = cv2.resize(gray, (108, 160), interpolation=cv2.INTER_NEAREST_EXACT)
    if previous is None:
        return grid, [0., 0., 0.]
    diff = cv2.absdiff(grid, previous)
    central = diff[:116, 18:91]
    outer = np.concatenate((diff[:12].ravel(), diff[12:, :15].ravel(), diff[12:, 94:].ravel()))
    return grid, [round(float(central.mean()), 3), round(float(outer.mean()), 3),
                  round(float((central > 25).mean()), 4)]


def lettering(gray, unit):
    """High-contrast vertical stroke bands; require independent contours below."""
    h, w = gray.shape
    start, end, d = int(h*.42), round(h*.954), max(1, round(h/480))
    body = gray[start:end]
    center = body[:, d:-d]
    white = (center > 173) & (cv2.subtract(center, np.minimum(body[:, :-2*d], body[:, 2*d:])) > 67)
    white[:, 1:] &= ~white[:, :-1]
    totals = white.sum(axis=1)
    bands = []
    gap = max(2, round(h/280))
    for k in np.flatnonzero(totals >= 7):
        px = np.flatnonzero(white[k])
        left, right = int(px[0])+d, int(px[-1])+d
        if right-left <= w*.11 or left >= w*.58 or right <= w*.42:
            continue
        y = int(k)+start
        if not bands or y-bands[-1][3] > gap:
            bands.append([left, y, right, y+1, int(totals[k])])
        else:
            row = bands[-1]
            row[:] = [min(row[0],left), row[1], max(row[2],right), y+1, max(row[4],int(totals[k]))]
    return [[round(c*unit, 1) for c in row[:4]]+[row[4]] for row in bands
            if h*.008 <= row[3]-row[1]-1 <= h*.14 and row[4] >= 9]


def text_boxes(gray, unit):
    h, w = gray.shape
    edges = cv2.Canny(gray, 90, 190)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(3, w//48), max(1, h//250)))
    joined = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(joined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    result = []
    for c in contours:
        x, y, a, b = cv2.boundingRect(c)
        if a >= max(w*.042, 1.2*b) and h*.01 <= b <= h*.16:
            if cv2.countNonZero(edges[y:y+b, x:x+a]) >= .085*a*b:
                result.append([round(k*unit, 1) for k in (x, y, x+a, y+b)])
    return result


def hand_region(rgba, gray, last, face, unit):
    """Conservative gesture proxy. Do not claim joints from color alone."""
    if last is None or not face:
        return None
    h, w = gray.shape
    x, y, a, b = face
    # Look for moving regions, excluding the head and neck. Include colorful
    # hands and also large motion without a skin-color requirement.
    moved = cv2.threshold(cv2.absdiff(gray, last), 21, 255, cv2.THRESH_BINARY)[1]
    moved[max(0,y-b//2):y+5*b//4, max(0,x-a//6):x+7*a//6] = 0
    moved[:y+b//3] = 0
    count = cv2.countNonZero(moved)
    if count < .006*a*b or count > .18*h*w:
        return None
    color = cv2.cvtColor(rgba, cv2.COLOR_RGB2YCrCb)
    skin = cv2.inRange(color, (25, 128, 68), (252, 184, 135))
    side = max(3, a//14)
    regions = cv2.dilate(moved, np.ones((side, side), dtype=np.uint8))
    contours, _ = cv2.findContours(regions, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    points = []
    for contour in contours:
        l, t, rw, rh = cv2.boundingRect(contour)
        if rw*rh < a*b*.032 or rw > 1.6*a or rh > 1.6*b:
            continue
        area = np.s_[t:t+rh, l:l+rw]
        if cv2.countNonZero(skin[area]) >= .12*rw*rh or cv2.countNonZero(moved[area]) >= .06*a*b:
            points.append((l,t,l+rw,t+rh))
    if points:
        l, t, r, bottom = zip(*points)
        return [round(v*unit, 1) for v in (min(l), min(t), max(r), max(bottom))]


def eye_detail(area, x, y, width):
    """Height of central dark detail relative to the detected eye patch.

    A narrow lid line or a low-contrast patch does not enable an accent.
    This is a conservative visibility cue, not an eyelid landmark.
    """
    half = max(2, round(width*.27))
    cx, cy = round(x), round(y)
    patch = area[max(0,cy-half):cy+half, max(0,cx-half):cx+half]
    if patch.size < 36:
        return 0.
    low, high = np.percentile(patch,[12,80])
    if high-low < 28:
        return 0.
    central = patch[:,patch.shape[1]//4:3*patch.shape[1]//4]
    dark = (central <= low+(high-low)*.23).mean(axis=1)
    return min(.4, float((dark>.24).sum())/width)


def eye_pair(gray, box, cascade):
    x, y, w, h = box
    area = gray[y+h//7:y+round(.63*h), x:x+w]
    min_side = max(10, round(.15*w))
    hits = cascade.detectMultiScale(area, scaleFactor=1.11, minNeighbors=4,
                                    minSize=(min_side, min_side))
    eyes = [(float(a+b/2), float(c+d/2), int(b)) for a,c,b,d in hits]
    for lx,ly,lw in eyes:
        for rx,ry,rw in eyes:
            if .20*w < rx-lx < .62*w and lx < w/2 < rx and abs(ry-ly) < .115*h:
                detail = min(eye_detail(area, lx, ly, lw), eye_detail(area, rx, ry, rw))
                return y+h//7+(ly+ry)/2, round(detail, 3)
    return None


def locate(gray, row, unit, models):
    h, w = gray.shape
    cascade, eye = models
    side = max(24, round(h*.06))
    boxes = cascade.detectMultiScale(cv2.equalizeHist(gray), scaleFactor=1.12,
                                    minNeighbors=6, minSize=(side, side))
    row['people'] = len(boxes)
    if not len(boxes):
        return None
    if len(boxes) > 1:
        row['lowest'] = round(min(h, max(y+1.08*b for x,y,a,b in boxes))*unit, 2)
    box = tuple(map(int, max(boxes, key=lambda r: r[2])))
    x, y, a, b = box
    eyes = eye_pair(gray, box, eye)
    # A rectangle alone protects its lower edge against subtitles, but cannot
    # authorize exposure or crop changes. No fabricated eyelid landmarks.
    confidence = .72 if eyes is not None else .35
    level, detail = eyes if eyes is not None else (y+.4*b, 0.)
    coords = (x+a/2, level, a, b, x+a/2, min(h,y+1.08*b), max(0,y-.49*b))
    row['face'] = [round(v*unit, 2) for v in coords]+[detail, confidence]
    return box


def observe(source, width, height, stride, models):
    previous = last = None
    unit = 1920 / height
    # Use the full analysis resolution for text. Detect faces and gestures on
    # a bounded scale while preserving the original display clock.
    small_h = min(height, 432)
    small_w = round(width*small_h/height)
    small_unit = 1920 / small_h
    index = 0
    while True:
        data = source.read(width*height*4)
        if not data:
            if not index:
                raise ValueError('取景检测没有收到图像')
            return
        if len(data) != width*height*4:
            raise ValueError('取景检测收到不完整的图像')
        rgba = np.frombuffer(data, dtype=np.uint8).reshape(height,width,4)
        gray = cv2.cvtColor(rgba, cv2.COLOR_RGBA2GRAY)
        previous, delta = movement(gray, previous)
        row = dict(n=index, delta=delta)
        if bands := lettering(gray, unit):
            row['strokes'] = bands
        small = cv2.resize(gray, (small_w,small_h), interpolation=cv2.INTER_AREA)
        face = locate(small, row, small_unit, models)
        if index % stride == 0:
            if regions := text_boxes(gray, unit):
                row['text'] = regions
            if face and last is not None:
                rgb = cv2.resize(rgba, (small_w,small_h), interpolation=cv2.INTER_AREA)
                if gesture := hand_region(rgb, small, last, face, small_unit):
                    row['hand'] = gesture
            last = small
        yield row
        index += 1


if __name__ == '__main__':
    width, height, stride = map(int, sys.argv[1:])
    if not (64 <= width <= 1280 and 64 <= height <= 1280 and 1 <= stride <= 120):
        sys.exit('取景分析尺寸或帧间隔无效')
    cv2.setNumThreads(2)
    for record in observe(sys.stdin.buffer, width, height, stride, cascades()):
        print(json.dumps(record, separators=(',', ':'), allow_nan=False))
