#!/usr/bin/env python3
"""Key the lip-sync band and lay it into the plate: face inset bottom right, background gone.

    python3 pipeline/composite.py --plate out/plate.mp4 --band out/band/esrgan_strip_1080x960.mp4 \
        --timeline out/voice/timeline.json --out out/reel.mp4

The band is the 1080x960 strip the Kaggle kernel returns: his head and shoulders on a plain
curtain. Keying is a per-frame person matte from MediaPipe's selfie segmenter, smoothed over time
so the edge does not crawl, feathered by a pixel and a half. The matte is written as a short
grey clip first and then used as an alpha channel, which keeps the heavy work out of ffmpeg.

Geometry is the reel pk approved: the keyed cutout 360 px wide, bottom right, above the TikTok
UI. The captions are drawn LAST, over the cutout: they are the one thing that must be readable,
and a caption block that reaches above the cutout's bottom edge would otherwise lose its first
line behind his jacket. The voice track is the only sound.
"""
import argparse
import subprocess
import sys
from pathlib import Path

from common import ROOT, die, duration, probe, read_json, run, say
import captions

OUT_W, OUT_H = 1080, 1920
# The size pk approved on 28 December: his head 430 px wide, beanie top at y 902, the cutout
# centred on the frame. The scale and the offset are worked out from the matte itself, so a
# band framed slightly differently still lands the same way.
HEAD_PX = 430        # his head, in the finished frame
CARD_W, CARD_H = 640, 679    # the card it sits in, as approved: x 220..860, y 890..1569
CARD_X, CARD_Y = 220, 890
HEAD_INSET_TOP = 12  # beanie top at y 902 inside a card that starts at 890
FPS = 30


def build_mask(band, mask_path, model):
    import cv2
    import mediapipe as mp
    import numpy as np
    from mediapipe.tasks.python import BaseOptions, vision

    opts = vision.ImageSegmenterOptions(
        base_options=BaseOptions(model_asset_path=str(model)), output_confidence_masks=True)
    seg = vision.ImageSegmenter.create_from_options(opts)

    bd, bw, bh = probe(band)
    if bw == 0:
        die('%s has no usable video stream' % band, 2)

    cap = cv2.VideoCapture(str(band))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    enc = subprocess.Popen(
        ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', '%dx%d' % (bw, bh),
         '-r', str(fps), '-i', '-', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16',
         '-pix_fmt', 'gray', str(mask_path)], stdin=subprocess.PIPE)

    prev = None
    n = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        res = seg.segment(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
        m = res.confidence_masks[0].numpy_view()[:, :, 0]
        m = cv2.resize(m, (bw, bh), interpolation=cv2.INTER_LINEAR)
        # 0.35 .. 0.72 is the soft edge: below that it is background, above it is him
        alpha = np.clip((m - 0.35) / 0.37, 0.0, 1.0).astype(np.float32)
        if prev is not None:
            alpha = 0.55 * prev + 0.45 * alpha     # the matte must not crawl frame to frame
        prev = alpha
        alpha = cv2.GaussianBlur(alpha, (5, 5), 1.4)
        # the strip stops at the shoulders, and a straight cut across his chest reads as a box
        # sitting on the plate. Fade the last 70 px out so the cutout ends in the food, not on a line.
        fade = 70
        ramp = np.ones((bh, 1), dtype=np.float32)
        ramp[bh - fade:] = np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
        alpha = alpha * ramp
        # The still is cropped to its own frame, so his shoulders run into the left and right
        # edges and the picture ends across his chest. Keyed as they are, those three edges are
        # straight lines lying on the food and the cutout reads as a pasted card. Feather the
        # alpha out at each of them and the body dissolves into the plate instead.
        edge = 90
        xs = np.ones((1, bw), dtype=np.float32)
        ramp_x = np.linspace(0.0, 1.0, edge, dtype=np.float32)
        xs[0, :edge] = ramp_x
        xs[0, -edge:] = ramp_x[::-1]
        alpha = alpha * xs
        enc.stdin.write((alpha * 255.0).astype(np.uint8).tobytes())
        n += 1
    cap.release()
    enc.stdin.close()
    rc = enc.wait()
    try:
        seg.close()
    except Exception:
        pass
    if rc != 0 or n == 0:
        die('the matte pass wrote %d frames (ffmpeg rc %s)' % (n, rc))
    say('matte: %d frames at %dx%d from %s' % (n, bw, bh, Path(band).name))
    return bd


def head_box(mask_path):
    """(person top, head width, head centre) in the band's own pixels, from the matte."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(mask_path))
    picks = []
    i = 0
    while len(picks) < 7:
        ok, frame = cap.read()
        if not ok:
            break
        if i % 5 == 0:
            picks.append(frame[:, :, 0])
        i += 1
    cap.release()
    if not picks:
        die('the matte has no frames to measure')
    m = np.median(np.stack(picks), axis=0)
    rows = np.where(m.max(axis=1) > 150)[0]
    if len(rows) < 10:
        die('the matte found nobody in the band')
    top = int(rows.min())
    band_h = int(rows.max() - top)
    head_rows = m[top:top + int(band_h * 0.45), :]
    cols = np.where(head_rows.max(axis=0) > 150)[0]
    if len(cols) < 10:
        die('the matte has no head to measure')
    left, right = int(cols.min()), int(cols.max())
    return top, (right - left), (left + right) / 2.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--plate', required=True)
    ap.add_argument('--band', required=True)
    ap.add_argument('--timeline', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--model', default=str(Path(__file__).resolve().parent.parent / 'models' / 'selfie_segmenter.tflite'))
    ap.add_argument('--head-width', type=int, default=HEAD_PX)
    ap.add_argument('--card-y', type=int, default=CARD_Y)
    ap.add_argument('--fontsdir', default=str(ROOT / 'fonts'))   # a font dropped here wins over the system one
    a = ap.parse_args()

    tl = read_json(a.timeline)
    total = float(tl['total'])
    voice = tl['voice']
    for p in (a.plate, a.band, voice):
        if not Path(p).is_file():
            die('there is no %s' % p, 2)

    pd, pw, ph = probe(a.plate)
    if (pw, ph) != (OUT_W, OUT_H):
        die('the plate is %dx%d, not %dx%d' % (pw, ph, OUT_W, OUT_H), 2)
    bd, bw, bh = probe(a.band)
    if abs(bd - total) > 0.35:
        die('the band is %.2fs but the voice track is %.2fs, so the mouth would drift'
            % (bd, total), 2)

    mask = Path(a.out).with_suffix('.mask.mp4')
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    caps = Path(a.out).with_suffix('.captions.ass')
    captions.write(caps, tl['lines'], total, a.fontsdir)
    say('captions: %d lines, drawn over the cutout at %s' % (len(tl['lines']), caps.name))
    build_mask(a.band, mask, a.model)

    top, head_w, head_cx = head_box(mask)
    s = a.head_width / float(head_w)
    face_w = int(round(bw * s / 2.0)) * 2
    face_h = int(round(bh * s / 2.0)) * 2
    # the card is a window around the head, not the whole band: head 430 wide, beanie top 12 px
    # into a 640x679 card that lands at 220,890
    cx0 = int(round(head_cx * s - CARD_W / 2.0))
    cy0 = int(round(top * s - HEAD_INSET_TOP))
    cx0 = max(0, min(cx0, face_w - CARD_W))
    cy0 = max(0, min(cy0, face_h - CARD_H))
    x, y = CARD_X, a.card_y
    say('head %d px wide at %d from the top of the band; card %dx%d cropped from %d,%d of the %dx%d cutout, laid at %d,%d'
        % (head_w, top, CARD_W, CARD_H, cx0, cy0, face_w, face_h, x, y))

    # the scaled band can be shorter than the approved card (a 430 px head in a 1080x960 strip
    # comes out 618 tall against a 679 card), and cropping past the input edge is an invalid
    # filtergraph. Pad the bottom first, in the band and the matte alike, so the crop always fits.
    pad_h = max(face_h, CARD_H + CARD_H % 2)
    vf = (
        '[1:v]scale=%d:%d:flags=lanczos,pad=%d:%d:0:0,fps=%d,crop=%d:%d:%d:%d[band];'
        '[2:v]scale=%d:%d:flags=lanczos,pad=%d:%d:0:0,format=gray,fps=%d,crop=%d:%d:%d:%d[m];'
        '[band][m]alphamerge,format=rgba[cut];'
        '[0:v][cut]overlay=%d:%d:format=auto,ass=%s:fontsdir=%s[v]'
        % (face_w, face_h, face_w, pad_h, FPS, CARD_W, CARD_H, cx0, cy0,
           face_w, face_h, face_w, pad_h, FPS, CARD_W, CARD_H, cx0, cy0, x, y,
           caps, a.fontsdir)
    )
    run(['ffmpeg', '-v', 'error', '-y', '-i', a.plate, '-i', a.band, '-i', str(mask), '-i', voice,
         '-filter_complex', vf, '-map', '[v]', '-map', '3:a',
         '-t', '%.3f' % total, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
         '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', a.out])

    rd, rw, rh = probe(a.out)
    if (rw, rh) != (OUT_W, OUT_H) or abs(rd - total) > 0.5:
        die('the reel came out %dx%d at %.2fs against %dx%d at %.2fs'
            % (rw, rh, rd, OUT_W, OUT_H, total))
    say('reel %s, %.2fs, head %d px wide in a %dx%d card at %d,%d, captions over the cutout, voice only'
        % (a.out, rd, a.head_width, CARD_W, CARD_H, x, y))
    print('REEL=%s' % a.out, flush=True)


if __name__ == '__main__':
    sys.exit(main())
