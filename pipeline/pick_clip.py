#!/usr/bin/env python3
"""Pick one clip from clips/manifest.json at random and write out/clip.json.

    python3 pipeline/pick_clip.py --out out/clip.json            # random
    python3 pipeline/pick_clip.py --out out/clip.json --clip korean-carbo-noodles
    python3 pipeline/pick_clip.py --out out/clip.json --seed 7   # repeatable

The manifest is the record of where each clip came from: creator, licence, source URL and
whether permission exists. The credit line burned at the top of the frame comes from here, so a
clip whose permission is not settled never reaches a reel by accident.
"""
import argparse
import random
import sys
from pathlib import Path

from common import ROOT, die, read_json, say, write_json


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', default=str(ROOT / 'clips' / 'manifest.json'))
    ap.add_argument('--out', required=True)
    ap.add_argument('--clip', default='')
    ap.add_argument('--seed', default='')
    a = ap.parse_args()

    m = read_json(a.manifest)
    clips = m.get('clips') or []
    if not clips:
        die('the manifest has no clips', 2)

    usable = [c for c in clips if c.get('usable', True)]
    if not usable:
        die('every clip in the manifest is marked unusable', 2)

    if a.clip:
        hit = [c for c in usable if c['id'] == a.clip]
        if not hit:
            die('there is no usable clip with id %r; the manifest has %s'
                % (a.clip, ', '.join(c['id'] for c in usable)), 2)
        clip = hit[0]
        how = 'asked for'
    else:
        rng = random.Random(int(a.seed)) if a.seed else random.SystemRandom()
        clip = rng.choice(usable)
        how = 'seed %s' % a.seed if a.seed else 'random'

    f = Path(a.manifest).parent.parent / clip['file'] if not Path(clip['file']).is_absolute() else Path(clip['file'])
    if not f.is_file():
        die('the manifest names %s but that file is not in the repo' % f, 2)

    write_json(a.out, {
        'clip': clip,
        'how': how,
        'credit': m.get('credit_prefix', 'Footage:  ') + clip['credit'],
        'manifest': str(Path(a.manifest).resolve()),
    })
    say('picked %s (%s): %s, %s, %s' % (clip['id'], how, clip['dish'], clip['creator'], clip['licence']))
    say('credit line: %s' % (m.get('credit_prefix', 'Footage:  ') + clip['credit']))
    print('CLIP_ID=' + clip['id'], flush=True)


if __name__ == '__main__':
    sys.exit(main())
