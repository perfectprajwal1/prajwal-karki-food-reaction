#!/usr/bin/env python3
"""The plate: the chosen clip full frame at 1080x1920 with the credit line.

    python3 pipeline/build_plate.py --clip-json out/clip.json --timeline out/voice/timeline.json \
        --out out/plate.mp4

Geometry, the same as the reel pk approved on 28 December: the clip fills the frame and the
credit sits on top. The captions are NOT here: they are drawn in composite.py after the band, so
that the keyed cutout cannot cover them.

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
CREDIT_SIZE = 46
CREDIT_MARGIN_V = 54
FONT = 'Noto Sans Devanagari'   # installed on the runner by the workflow


def ass_time(t):
    hh = int(t // 3600)
    mm = int(t % 3600 // 60)
    ss = t % 60
    return '%d:%02d:%05.2f' % (hh, mm, ss)


def ass(path, credit, total):
    """The credit line only. The captions are drawn in composite.py, after the band.

    They used to be burned in here, which put them under the keyed cutout: a two-line caption
    lost its first line behind his jacket. Anything that must be readable in the finished reel
    has to be drawn after the band, so the plate carries the credit and nothing else.
    """
    head = (
        '[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\nWrapStyle: 0\n'
        'ScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n'
        '[V4+ Styles]\n'
        'Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,'
        'Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,'
        'Alignment,MarginL,MarginR,MarginV,Encoding\n'
        'Style: Credit,%s,%d,&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,-1,0,0,0,100,100,0,0,1,4.0,1.5,8,40,40,%d,1\n\n'
        '[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n'
        % (OUT_W, OUT_H, FONT, CREDIT_SIZE, CREDIT_MARGIN_V))
    Path(path).write_text(head + 'Dialogue: 0,%s,%s,Credit,,0,0,0,,%s\n'
                          % (ass_time(0.0), ass_time(total), credit), encoding='utf-8')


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
    caps = tmp / 'credit.ass'
    ass(caps, picked['credit'], total)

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
    say('plate %s, %.2fs at %dx%d, the credit only; the captions are drawn after the band'
        % (a.out, pd, pw, ph))
    print('PLATE=%s' % a.out, flush=True)


if __name__ == '__main__':
    sys.exit(main())
