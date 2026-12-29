#!/usr/bin/env python3
"""The Nepali captions, drawn over the finished picture rather than into the plate.

    write(path, lines, total, fontsdir)   # an .ass file the composite overlays last

They have to come after the keyed cutout, not before it: the cutout is drawn over the plate, and
a caption that reaches above the cutout's bottom edge loses the top of its block behind his
jacket. Measured: a two-line block occupies y 1410..1578 and the cutout's bottom sits at about
1478, so the first line of a wrapped caption used to disappear.

Geometry, all measured at 1080x1920 rather than guessed: fontsize 66 gives a 46 px glyph height,
the block is centred with 90 px side margins, and its lowest ink sits 342 px above the bottom of
the frame, clear of TikTok's username, caption and buttons. Corners are rounded by drawing the
plate as a vector path, because the subtitle box the renderer would draw is a hard rectangle that
reads as a caption track.
"""
import math
import shutil
import tempfile
from pathlib import Path

from common import run

OUT_W, OUT_H = 1080, 1920
FONT = 'Noto Sans Devanagari'
CAP_SIZE = 66
CAP_MARGIN_L, CAP_MARGIN_R, CAP_MARGIN_V = 90, 90, 360
CAP_MAX_CHARS = 36          # keeps most lines on one line, and never more than two
CAP_PAD = 18                # space between the text and the edge of its plate
CAP_RADIUS = 24             # rounded corners, so it does not read as a subtitle track
CAP_BOTTOM = 342            # measured: with MarginV 360 the lowest ink lands here


def ass_time(t):
    hh = int(t // 3600)
    mm = int(t % 3600 // 60)
    ss = t % 60
    return '%d:%02d:%05.2f' % (hh, mm, ss)


def wrap2(text):
    """Break a line into at most two, on word boundaries, near the middle when it must be cut."""
    words = (text or '').split()
    if not words:
        return ''
    out, cur = [], ''
    for w in words:
        cand = (cur + ' ' + w).strip()
        if len(cand) <= CAP_MAX_CHARS or not cur:
            cur = cand
        else:
            out.append(cur)
            cur = w
    if cur:
        out.append(cur)
    if len(out) == 2 and len(out[1]) * 2 < len(out[0]):
        out = []
    if not out or len(out) > 2:
        whole = ' '.join(words)
        half = len(whole) // 2
        best, best_d = None, None
        pos = 0
        for w in words[:-1]:
            pos += len(w) + 1
            d = abs(pos - half)
            if best_d is None or d < best_d:
                best, best_d = pos, d
        left, right = whole[:best].strip(), whole[best:].strip()
        out = [left, right]
    return '\\N'.join(out)


def measure(text, fontsdir):
    """Width and ink height of a wrapped caption, measured by the renderer that will draw it.

    Devanagari has to be shaped, so a plain font library measures it wrong. This renders the line
    once, on black, with the caption style and reads the ink box back.
    """
    from PIL import Image
    tmp = Path(tempfile.mkdtemp(prefix='capmeasure-'))
    probe = tmp / 'm.ass'
    probe.write_text(
        '[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: 400\nWrapStyle: 2\n'
        'ScaledBorderAndShadow: yes\n\n[V4+ Styles]\n'
        'Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,'
        'Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,'
        'Alignment,MarginL,MarginR,MarginV,Encoding\n'
        'Style: Cap,%s,%d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n\n'
        '[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n'
        'Dialogue: 0,0:00:00.00,0:00:10.00,Cap,,0,0,0,,%s\n'
        % (OUT_W, FONT, CAP_SIZE, text), encoding='utf-8')
    png = tmp / 'm.png'
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=black:s=%dx400' % OUT_W,
         '-vf', 'ass=%s:fontsdir=%s' % (probe, fontsdir), '-frames:v', '1', str(png)])
    bb = Image.open(png).convert('L').point(lambda v: 255 if v > 40 else 0).getbbox()
    shutil.rmtree(tmp, ignore_errors=True)
    if not bb:
        return 0, 0
    return bb[2] - bb[0], bb[3] - bb[1]


def rounded_path(w, h, r):
    """An ASS vector path for a rounded rectangle, corners approximated with six segments."""
    r = min(r, w / 2.0, h / 2.0)
    pts = []

    def arc(cx, cy, a0, a1):
        for i in range(7):
            a = a0 + (a1 - a0) * i / 6.0
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

    arc(r, r, math.pi, 1.5 * math.pi)
    arc(w - r, r, 1.5 * math.pi, 2.0 * math.pi)
    arc(w - r, h - r, 0.0, 0.5 * math.pi)
    arc(r, h - r, 0.5 * math.pi, math.pi)
    return 'm %.1f %.1f l ' % pts[0] + ' '.join('%.1f %.1f' % q for q in pts[1:])


def write(path, lines, total, fontsdir):
    """Write the caption .ass: one rounded plate and one centred text event per line."""
    head = (
        '[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\nWrapStyle: 2\n'
        'ScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n'
        '[V4+ Styles]\n'
        'Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,'
        'Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,'
        'Alignment,MarginL,MarginR,MarginV,Encoding\n'
        'Style: Cap,%s,%d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,2,%d,%d,%d,1\n'
        'Style: Plate,%s,%d,&H60000000,&H60000000,&H60000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n\n'
        '[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n'
        % (OUT_W, OUT_H, FONT, CAP_SIZE, CAP_MARGIN_L, CAP_MARGIN_R, CAP_MARGIN_V,
           FONT, CAP_SIZE))
    body = []
    for i, ln in enumerate(lines):
        start = max(0.0, ln['start'] - 0.10)
        end = (lines[i + 1]['start'] - 0.15) if i + 1 < len(lines) else min(total - 0.05, ln['end'] + 0.45)
        if end <= start:
            end = start + 0.4
        wrapped = wrap2(ln['text'])
        tw, th = measure(wrapped, fontsdir)
        bw, bh = tw + 2 * CAP_PAD, th + 2 * CAP_PAD
        x = (OUT_W - bw) / 2.0
        y = OUT_H - CAP_BOTTOM - bh
        body.append('Dialogue: 1,%s,%s,Plate,,0,0,0,,{\\an7\\pos(%d,%d)\\p1}%s'
                    % (ass_time(start), ass_time(end), int(round(x)), int(round(y)),
                       rounded_path(bw, bh, CAP_RADIUS)))
        body.append('Dialogue: 2,%s,%s,Cap,,0,0,0,,%s' % (ass_time(start), ass_time(end), wrapped))
    Path(path).write_text(head + '\n'.join(body) + '\n', encoding='utf-8')
