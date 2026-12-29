#!/usr/bin/env python3
"""The plate: the chosen clip full frame at 1080x1920 with the Nepali captions and the credit.

    python3 pipeline/build_plate.py --clip-json out/clip.json --timeline out/voice/timeline.json \
        --out out/plate.mp4

Geometry, the same as the reel pk approved on 28 December: the clip fills the frame, the credit
sits on top, the captions run bottom left and stop clear of the face inset and of the TikTok UI.

A clip whose source burns its own watermark into the bottom of the frame can set "drop_bottom_px"
in the manifest; the 9:16 crop is then taken from the height that is left, which zooms in slightly
and cuts that strip off, instead of shipping the original channel's logo.
"""
import argparse
import math
import shutil
import sys
import tempfile
from pathlib import Path

from common import ROOT, die, duration, probe, read_json, repo_path, run, say

OUT_W, OUT_H = 1080, 1920
FPS = 30
# Caption size is set from a measured glyph height, not from a guess: at fontsize 66 a Devanagari
# line measures about 46 px tall at 1080 wide, which reads on a phone. The block sits bottom
# centred, its lowest pixel 340 px off the bottom, so TikTok's username, caption and buttons do
# not land on top of it, and the side margins keep it out of the edge UI too.
CAP_SIZE = 66
CAP_MARGIN_L, CAP_MARGIN_R, CAP_MARGIN_V = 90, 90, 360
CAP_MAX_CHARS = 36          # keeps most lines on one line, and never more than two
CAP_PAD = 18                # space between the text and the edge of its plate
CAP_RADIUS = 24             # rounded corners, so it does not read as a subtitle track
# With MarginV 360 the lowest ink of a caption lands 342 px above the bottom of the frame
# (measured, not assumed), so the plate is placed to that same line.
CAP_BOTTOM = 342
CREDIT_SIZE = 46
CREDIT_MARGIN_V = 54
FONT = 'Noto Sans Devanagari'   # installed on the runner by the workflow


def ass_time(t):
    hh = int(t // 3600)
    mm = int(t % 3600 // 60)
    ss = t % 60
    return '%d:%02d:%05.2f' % (hh, mm, ss)


def wrap2(text):
    """Break a line into at most two, on word boundaries, near the middle when it must be cut.

    The caption size is fixed, so a long line is wrapped by hand rather than left to the
    renderer: auto-wrap can produce a third line that runs under the TikTok UI.
    """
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
        # The greedy break left one word alone on the second line, which reads badly on screen.
        out = []
    if not out or len(out) > 2:
        # One line too long for two, or an unbalanced pair: cut at the word boundary closest to
        # the middle.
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

    Devanagari has to be shaped, so a plain font library measures it wrong (692 px against the
    real 531 for one of these lines). This renders the line once, on black, with the caption
    style and reads the ink box back.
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


def ass(path, lines, credit, total, fontsdir):
    head = (
        '[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\nWrapStyle: 0\n'
        'ScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n'
        '[V4+ Styles]\n'
        'Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,'
        'Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,'
        'Alignment,MarginL,MarginR,MarginV,Encoding\n'
        'Style: Cap,%s,%d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,2,%d,%d,%d,1\n'
        'Style: Plate,%s,%d,&H60000000,&H60000000,&H60000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n'
        'Style: Credit,%s,%d,&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,-1,0,0,0,100,100,0,0,1,4.0,1.5,8,40,40,%d,1\n\n'
        '[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n'
        % (OUT_W, OUT_H, FONT, CAP_SIZE, CAP_MARGIN_L, CAP_MARGIN_R, CAP_MARGIN_V,
           FONT, CAP_SIZE, FONT, CREDIT_SIZE, CREDIT_MARGIN_V))
    body = ['Dialogue: 0,%s,%s,Credit,,0,0,0,,%s' % (ass_time(0.0), ass_time(total), credit)]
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


def crop_chain(src_w, src_h, drop_bottom, crop_x=0):
    """9:16 crop that keeps the full width it can, dropping the bottom strip when asked.

    crop_x shifts the window off centre, which is how a clip whose burned-in text sits in one
    corner can still be used: the manifest records the shift and what it leaves out, and the
    finished reel is checked again before it can go out.
    """
    h = src_h - max(0, int(drop_bottom))
    w = int(round(h * OUT_W / float(OUT_H)))
    if w > src_w:
        w = src_w
        h = int(round(w * OUT_H / float(OUT_W)))
    x = (src_w - w) // 2 + int(crop_x)
    x = max(0, min(x, src_w - w))
    return 'crop=%d:%d:%d:0,scale=%d:%d:flags=lanczos' % (w, h, x, OUT_W, OUT_H)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--clip-json', required=True)
    ap.add_argument('--timeline', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--fontsdir', default=str(ROOT / 'fonts'))   # a font dropped here wins over the system one
    a = ap.parse_args()

    picked = read_json(a.clip_json)
    clip = picked['clip']
    tl = read_json(a.timeline)
    total = float(tl['total'])
    start = float((clip.get('trim') or {}).get('start', 0.0))
    src = repo_path(clip['file'])

    d, w, h = probe(src)
    if w == 0:
        die('%s has no usable video stream' % src, 2)
    loop = start + total > d + 0.5
    if loop:
        # The voice runs longer than the clip. Play the clip again rather than stopping short.
        say('the cut wants %.1fs and %s is %.1fs, so the clip plays twice'
            % (total, src.name, d))

    tmp = Path(a.out).parent
    tmp.mkdir(parents=True, exist_ok=True)
    caps = tmp / 'captions.ass'
    ass(caps, tl['lines'], picked['credit'], total, a.fontsdir)

    frame = clip.get('frame') or {}
    chain = (crop_chain(w, h, frame.get('drop_bottom_px', 0), frame.get('crop_x', 0)) +
             ',unsharp=5:5:0.35:5:5:0,eq=contrast=1.05:brightness=0.012:saturation=1.10'
             ',fps=%d,setsar=1,ass=%s:fontsdir=%s' % (FPS, caps, a.fontsdir))

    loopargs = ['-stream_loop', '-1'] if loop else []
    run(['ffmpeg', '-v', 'error', '-y'] + loopargs + ['-ss', '%.3f' % start, '-t', '%.3f' % (total + 0.3),
         '-i', str(src), '-vf', chain, '-t', '%.3f' % total, '-an',
         '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p',
         '-movflags', '+faststart', a.out])

    pd, pw, ph = probe(a.out)
    if (pw, ph) != (OUT_W, OUT_H):
        die('the plate came out %dx%d, not %dx%d' % (pw, ph, OUT_W, OUT_H))
    say('plate %s, %.2fs at %dx%d, %d captions and the credit' % (a.out, pd, pw, ph, len(tl['lines'])))
    print('PLATE=%s' % a.out, flush=True)


if __name__ == '__main__':
    sys.exit(main())
