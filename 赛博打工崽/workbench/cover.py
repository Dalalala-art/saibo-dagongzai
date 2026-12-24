#!/usr/bin/env python3
"""Extract a clean frame or combine approved 064 artwork on a 3:4 canvas."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess

from PIL import Image, ImageChops, ImageFilter, ImageOps

WIDTH, HEIGHT = 1080, 1440
RESAMPLE = Image.Resampling.LANCZOS
TITLE_STYLE = 'studio-20261218'
PLATE = (0, 853, WIDTH, 1232)


def title_ink(path, target_height):
    # Incoming artwork is unstyled lettering only. The colors, outline and
    # shadow are independent of the selected photograph.
    with Image.open(path) as source:
        alpha = source.convert('RGBA').getchannel('A')
    if alpha.getextrema() != (0, 255):
        raise ValueError(f'请提供透明底、实心、无描边和光晕的字层：{path}')
    alpha = alpha.crop(alpha.getbbox())
    width = round(alpha.width * target_height / alpha.height)
    if not 0 < width <= WIDTH:
        raise ValueError('按参考字高排版后字层过宽，请先复核字距或精简标题')
    return alpha.resize((width, target_height), RESAMPLE)


def title_layers(directory, plan):
    """Full-size, independent overlays in paint order. Coordinates are ink bounds."""
    def ink(mask, color):
        layer = Image.new('RGBA', mask.size, color)
        layer.putalpha(mask)
        return layer

    main, sub = plan['main'], plan['sub']
    if any('y' in row or 'width' in row for row in (main, sub)):
        raise ValueError('请移除旧标题的 y 和 width，按新参照由字面高度定位')
    a = title_ink(directory / main['file'], 106)
    b = title_ink(directory / sub['file'], 121)
    x = (WIDTH - a.width)//2 + int(main.get('opticalShift', 0))
    if abs(int(main.get('opticalShift', 0))) > 45 or x < 10 or x + a.width > WIDTH - 10:
        raise ValueError('第一行标点或白边超出参照范围，请核对字距')
    if b.width > 1030 or b.width <= a.width:
        raise ValueError('下行应比上行宽，两侧保留字面边距，请核对字数和间距')
    plate = Image.new('RGBA', (WIDTH, HEIGHT))
    plate.paste((255, 255, 255, 102), PLATE)

    # Dilate with a disk for the rounded white outer contour.
    padded = ImageOps.expand(a, 10)
    edge = padded.copy()
    for dy in range(-9, 10):
        radius = int((81 - dy*dy)**0.5)
        for dx in range(-radius, radius+1):
            edge = ImageChops.lighter(edge, ImageChops.offset(padded, dx, dy))
    top = Image.new('RGBA', plate.size)
    top.alpha_composite(ink(edge.filter(ImageFilter.GaussianBlur(0.5)), '#FFFFFF'), (x-10, 890))
    top.alpha_composite(ink(a, '#AB4A37'), (x, 900))

    # The halo follows the glyphs, with a slight downward offset.
    x = (WIDTH - b.width)//2
    shadow = Image.new('L', (WIDTH, PLATE[3]-PLATE[1]))
    shadow.paste(b, (x, 1056-PLATE[1]))
    shadow = shadow.filter(ImageFilter.MaxFilter(25)).filter(ImageFilter.GaussianBlur(10))
    bottom = Image.new('RGBA', plate.size)
    bottom.alpha_composite(ink(shadow, '#B71C1C'), (0, PLATE[1]))
    bottom.alpha_composite(ink(b, '#FFBF17'), (x, 1050))
    return {'plate': plate, 'main': top, 'sub': bottom}


def extract(video, time, output):
    if time < 0:
        raise ValueError('截帧时间需为非负秒数')
    probe = subprocess.check_output(
        ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
         '-show_entries', 'stream=color_transfer', '-of', 'json', str(video)]
    )
    streams = json.loads(probe)['streams']
    if not streams:
        raise ValueError('文件没有视频轨')
    command = ['ffmpeg', '-nostdin', '-v', 'error', '-n', '-ss', str(time), '-i',
               str(video), '-map', '0:v:0', '-frames:v', '1']
    if streams[0].get('color_transfer') in {'arib-std-b67', 'smpte2084'}:
        command += ['-vf', 'zscale=p=bt709:t=bt709:m=bt709:npl=820,format=yuv420p,eq=saturation=0.84']
    subprocess.run([*command, str(output)], check=True)
    if not output.is_file():
        raise ValueError('该时间没有可解码的视频帧')
    with Image.open(output) as frame:
        frame.verify()


def transparent_layer(file, width, angle=0):
    with Image.open(file) as source:
        layer = source.convert('RGBA')
    alpha = layer.getchannel('A')
    if alpha.getextrema() != (0, 255):
        raise ValueError(f'图层需包含实色和真实透明背景：{file}')
    layer = layer.crop(alpha.getbbox())
    layer = layer.resize((width, round(width * layer.height / layer.width)), RESAMPLE)
    if angle:
        layer = layer.rotate(angle, Image.Resampling.BICUBIC, expand=True)
        layer = layer.crop(layer.getchannel('A').getbbox())
    return layer


def inside(box, width, height):
    left, top, right, bottom = box
    return 0 <= left < right <= width and 0 <= top < bottom <= height


def compose(plan_path, output):
    plan = json.loads(plan_path.read_text())
    directory = plan_path.parent
    crop = tuple(plan['crop'])
    face = tuple(plan['face'])
    left, top, right, bottom = crop
    with Image.open(directory / plan['frame']) as source:
        if not inside(crop, *source.size) or Fraction(right - left, bottom - top) != Fraction(3, 4):
            raise ValueError('裁切范围需在原帧内且为 3:4')
        base = source.convert('RGB').crop(crop).resize((WIDTH, HEIGHT), RESAMPLE)
    if not inside(face, WIDTH, HEIGHT):
        raise ValueError('请在成品坐标中标注完整脸部')
    cover = base.convert('RGBA')
    style = plan.get('titleStyle')
    if style not in (None, TITLE_STYLE):
        raise ValueError('标题参照版本无效')
    overlays = title_layers(directory, plan) if style == TITLE_STYLE else {}
    for layer in overlays.values():
        cover.alpha_composite(layer)
    # Reproduce older, explicitly positioned artwork without double styling.
    title_bottom = None
    for title in (() if overlays else ('main', 'sub')):
        data = plan[title]
        layer = transparent_layer(directory / data['file'], data['width'])
        y = data['y']
        if title_bottom is not None and y < title_bottom:
            raise ValueError('两行标题没有足够间距')
        x = (WIDTH-layer.width)//2
        if not inside((x,y,x+layer.width,y+layer.height),WIDTH,HEIGHT):
            raise ValueError(f'{title} 标题超出画布')
        cover.alpha_composite(layer,(x,y))
        title_bottom = y + layer.height
    for mark in plan.get('marks', []):
        layer = transparent_layer(directory / mark['file'], mark['width'], mark.get('angle', 0))
        x, y = mark['x'], mark['y']
        if not inside((x,y,x+layer.width,y+layer.height),WIDTH,HEIGHT):
            raise ValueError('语气符号超出画布')
        cover.alpha_composite(layer,(x,y))
    final = cover.convert('RGB')
    if ImageChops.difference(final.crop(face), base.crop(face)).getbbox():
        raise ValueError('有文字或符号进入脸部范围')
    thumbnail = output.with_name(output.stem+'-360.png')
    layer_dir = output.with_name(output.stem+'-title-layers')
    if output.exists() or thumbnail.exists() or (overlays and layer_dir.exists()):
        raise ValueError('输出名已存在，请为本次交付另取文件名')
    if overlays:
        layer_dir.mkdir()
        for name, layer in overlays.items():
            layer.save(layer_dir/(name+'.png'))
    final.save(output)
    final.resize((360,480),RESAMPLE).save(thumbnail)
    print(output)
    print(thumbnail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    frame = sub.add_parser('frame', help='从用户视频提取一帧 PNG')
    frame.add_argument('video', type=Path)
    frame.add_argument('time', type=float)
    frame.add_argument('output', type=Path)
    render = sub.add_parser('compose', help='合成真实照片、两行透明字层与可选符号')
    render.add_argument('plan', type=Path)
    render.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() != '.png':
            raise ValueError('输出格式为 PNG')
        if args.action == 'frame':
            extract(args.video, args.time, args.output)
        else:
            compose(args.plan, args.output)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
