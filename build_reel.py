#!/usr/bin/env python3
"""prajwal-karki reel: Commons source cut to 1080x1920 + presenter cutout + Nepali captions.

  python3 build_reel.py --out /downloads/prajwal-karki-reel1.mp4            # visual master, silent
  python3 build_reel.py --voice-dir /workspace/reaction-format/inputs/voice_r1 \
      --out /downloads/prajwal-karki-reel1.mp4                              # with voice lines muxed

Captions live in CAPTIONS below (text + start + end, seconds from reel start).
"""
import argparse, math, os, subprocess, tempfile, textwrap
import numpy as np
from PIL import Image, ImageFilter

SRC = '/tmp/hm.webm'          # Commons take, 1920x1080, 695.9 s
IN, OUT = 325.0, 346.4        # the cut: vendor at the wok -> noodles turned -> plate served
CROP = 'crop=517:920:701:0'   # top 920 lines only: drops burned-in English subs + watermark
REEL = OUT - IN

CAPTIONS = [
    ('अम्बो! सिंगापुरको होक्कियन मी!', 0.8, 4.4),
    ('हेर त, नुडल्स कराइमा कसरी फ्याँक्दै छ!', 5.0, 7.7),
    ('प्राउन र अन्डा पनि हाल्दै छ।', 8.4, 11.3),
    ('अब प्लेटमा... कति राम्रो देखिन्छ!', 12.0, 15.3),
    ('अम्बो, मुखमा पानी आयो। एउटा प्लेट अहिले नै चाहियो!', 16.1, 20.4),
]

# caption column: bottom left, clear of the presenter (x>570) and of the TikTok UI (bottom ~220 px)
CAP_MARGIN_L, CAP_MARGIN_R, CAP_MARGIN_V = 56, 524, 288
CAP_FONT = 'Noto Sans Devanagari'
CAP_SIZE = 58

p = argparse.ArgumentParser()
p.add_argument('--face', default='inputs/face_cut_placeholder.png')
p.add_argument('--source', default=SRC)
p.add_argument('--start', type=float, default=IN)
p.add_argument('--end', type=float, default=OUT)
p.add_argument('--voice-dir', default=None, help='dir with L1.wav..L5.wav')
p.add_argument('--head-px', type=int, default=410)
p.add_argument('--head-top', type=float, default=0.535)
p.add_argument('--head-cx', type=float, default=0.78)
p.add_argument('--out', default='/downloads/prajwal-karki-reel1.mp4')
a = p.parse_args()

reel = a.end - a.start

# ---------- presenter layer (same geometry as the approved format test) ----------
cut = Image.open(a.face).convert('RGBA')
al = np.array(cut)[:, :, 3]
ys, xs = np.where(al > 8)
cut = cut.crop((xs.min() - 2, ys.min() - 2, xs.max() + 3, ys.max() + 3))
W, H = cut.size
head_w = max(row.sum() for row in (np.array(cut)[:, :, 3][: int(H * 0.45), :] > 128))
s = a.head_px / float(head_w)
im = cut.resize((round(W * s), round(H * s)), Image.LANCZOS)
w, h = im.size
alpha = im.getchannel('A').filter(ImageFilter.GaussianBlur(0.8))
im.putalpha(alpha)
A0 = np.array(alpha)
cols = np.where(A0[: int(h * 0.45), :].max(axis=0) > 128)[0]
head_cx = (cols.min() + cols.max()) / 2.0
head_top = np.where(A0.max(axis=1) > 128)[0].min()

strip = int(round(a.head_px * 1.33))
left = int(head_cx - strip / 2)
canvas = Image.new('RGBA', (strip, h), (0, 0, 0, 0))
src = im.crop((max(0, left), 0, min(w, left + strip), h))
canvas.paste(src, (max(0, -left), 0), src)
Ac = np.array(canvas.getchannel('A')).astype(np.float32)
f = int(strip * 0.20)
ramp = np.ones(strip, dtype=np.float32)
for i in range(f):
    v = 0.5 - 0.5 * math.cos(math.pi * i / f)
    ramp[i] = v
    ramp[-1 - i] = v
Ac *= ramp[None, :]
canvas.putalpha(Image.fromarray(Ac.astype(np.uint8)))

P = 50
layer = Image.new('RGBA', (strip + 2 * P, h + 2 * P), (0, 0, 0, 0))
sh = Image.new('RGBA', (strip, h), (0, 0, 0, 0))
sh.putalpha(canvas.getchannel('A').point(lambda v: int(v * 0.40)))
sh = sh.filter(ImageFilter.GaussianBlur(24))
layer.paste(sh, (P + 15, P + 19), sh)
layer.paste(canvas, (P, P), canvas)

X = round(a.head_cx * 1080 - (head_cx - left + P))
Y = round(a.head_top * 1920 - (head_top + P))
tmp = tempfile.mkdtemp()
layer_png = os.path.join(tmp, 'face_layer.png')
layer.save(layer_png)

# ---------- captions ----------
def ass_time(t):
    hh = int(t // 3600); mm = int(t % 3600 // 60); ss = t % 60
    return f'{hh}:{mm:02d}:{ss:05.2f}'

ass = os.path.join(tmp, 'caps.ass')
with open(ass, 'w', encoding='utf-8') as fh:
    fh.write('[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n'
             'WrapStyle: 0\nScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n'
             '[V4+ Styles]\n'
             'Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,'
             'Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,'
             'Alignment,MarginL,MarginR,MarginV,Encoding\n'
             f'Style: Cap,{CAP_FONT},{CAP_SIZE},&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,'
             f'-1,0,0,0,100,100,0,0,1,5.0,2.0,1,{CAP_MARGIN_L},{CAP_MARGIN_R},{CAP_MARGIN_V},1\n\n'
             '[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n')
    for text, t0, t1 in CAPTIONS:
        if t1 > reel:
            t1 = reel - 0.1
        fh.write(f'Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Cap,,0,0,0,,{text}\n')

# ---------- render ----------
fc = (
    f"[0:v]{CROP},"
    "scale=1080:1920:flags=lanczos,unsharp=5:5:0.55:5:5:0,"
    "eq=contrast=1.06:brightness=0.015:saturation=1.10,fps=24,setsar=1[bg];"
    "[1:v]format=rgba,rotate='0.010*sin(2*PI*t/4.1)':c=none:ow=iw:oh=ih[face];"
    f"[bg][face]overlay=x='{X}+4*sin(2*PI*t/4.3)':y='{Y}+5*sin(2*PI*t/2.9)':eval=frame,"
    f"ass={ass},trim=0:{reel:.3f},setpts=PTS-STARTPTS[v]"
)

cmd = ['ffmpeg', '-v', 'error', '-y', '-ss', f'{a.start:.3f}', '-t', f'{reel + 0.5:.3f}',
       '-i', a.source, '-loop', '1', '-i', layer_png]
if a.voice_dir:
    for i in range(len(CAPTIONS)):
        cmd += ['-i', os.path.join(a.voice_dir, f'L{i + 1}.wav')]
    parts, mix = [], []
    for i, (_, t0, _t1) in enumerate(CAPTIONS):
        ms = int(round(t0 * 1000))
        parts.append(f'[{i + 2}:a]aresample=48000,adelay={ms}|{ms}[a{i}]')
        mix.append(f'[a{i}]')
    fc_audio = ';'.join(parts) + ';' + ''.join(mix) + \
        f'amix=inputs={len(CAPTIONS)}:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,' \
        f'apad=whole_dur={reel:.3f},atrim=0:{reel:.3f}[a]'
    fc = fc + ';' + fc_audio
    maps = ['-map', '[v]', '-map', '[a]']
else:
    cmd += ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo']
    maps = ['-map', '[v]', '-map', '2:a', '-shortest']

cmd += ['-filter_complex', fc] + maps + [
    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '19', '-preset', 'fast',
    '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', a.out]
subprocess.run(cmd, check=True)
print('wrote', a.out, f'{reel:.1f}s', 'overlay', X, Y)
