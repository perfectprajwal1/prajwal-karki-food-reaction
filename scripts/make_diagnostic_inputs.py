#!/usr/bin/env python3
"""Build the inputs composite.py wants, without Kaggle and without Gemini.

    python3 scripts/make_diagnostic_inputs.py

A real clip out of clips/manifest.json becomes the plate, a 20 second tone becomes the voice, and
the red-jacket still is looped into a 1080x960 band the way the Kaggle kernel returns one. Used by
.github/workflows/reel-diagnostics.yml so a composite failure can be reproduced on the runner in
minutes instead of waiting out the T4 queue.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOTAL = 20.0
CLIP_ID = 'spicy-buldak-seafood-boil'


def run(cmd):
    print('+ ' + ' '.join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=str(ROOT))


def main():
    out = ROOT / 'out'
    (out / 'voice').mkdir(parents=True, exist_ok=True)
    run([sys.executable, 'pipeline/pick_clip.py', '--out', 'out/clip.json', '--clip', CLIP_ID])

    lines = [{'text': 'लाइन %d' % i,
              'start': 0.5 + i * 2.6,
              'end': 0.5 + i * 2.6 + 2.0} for i in range(1, 8)]
    (out / 'voice' / 'timeline.json').write_text(
        json.dumps({'total': TOTAL, 'lead': 0.5, 'tail': 0.6, 'voice': 'out/voice/voice.wav',
                    'lines': lines}, ensure_ascii=False), encoding='utf-8')

    run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=220:duration=%d' % TOTAL,
         '-c:a', 'pcm_s16le', 'out/voice/voice.wav'])
    run([sys.executable, 'pipeline/build_plate.py', '--clip-json', 'out/clip.json',
         '--timeline', 'out/voice/timeline.json', '--out', 'out/plate.mp4'])
    run(['ffmpeg', '-v', 'error', '-y', '-loop', '1', '-i', 'assets/face-red-jacket.png',
         '-t', '%d' % TOTAL,
         '-vf', 'scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960',
         '-r', '30', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', 'out/band-diagnostic.mp4'])
    print('DIAGNOSTIC_INPUTS_OK', flush=True)


if __name__ == '__main__':
    main()
