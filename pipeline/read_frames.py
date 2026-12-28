#!/usr/bin/env python3
"""Cut still frames out of the chosen clip, so the script can be written from what is on screen.

    python3 pipeline/read_frames.py --clip-json out/clip.json --out out/frames --count 8

Rule 5 of docs/script-rules.md ("every line has to match what is on screen") is only enforceable
if the writer can see the clip. These frames go to Gemini with the rules, and the writer is told
to name nothing the frames do not show.
"""
import argparse
import sys
from pathlib import Path

from common import die, read_json, repo_path, run, say

W = 512


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--clip-json', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--count', type=int, default=8)
    a = ap.parse_args()

    c = read_json(a.clip_json)['clip']
    trim = c.get('trim') or {}
    start = float(trim.get('start', 0.0))
    secs = float(trim.get('seconds', 34.0))
    src = repo_path(c['file'])
    if not src.is_file():
        die('no clip at %s' % src, 2)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob('*.jpg'):
        old.unlink()

    # One pass over the window only: fps=count/seconds keeps the frames spread across the cut
    # and ffmpeg decodes nothing outside it.
    rate = max(0.05, a.count / max(1.0, secs))
    run(['ffmpeg', '-v', 'error', '-y', '-ss', '%.3f' % start, '-t', '%.3f' % secs, '-i', str(src),
         '-vf', 'fps=%.4f,scale=%d:-2' % (rate, W), '-q:v', '3', str(out / '%02d.jpg')])

    got = sorted(out.glob('*.jpg'))
    if len(got) < 4:
        die('only %d frames came out of %s; the clip may be shorter than the cut' % (len(got), src))
    say('%d frames from %s at %.1fs for %.1fs' % (len(got), src.name, start, secs))
    for f in got:
        print(f)


if __name__ == '__main__':
    sys.exit(main())
