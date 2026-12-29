#!/usr/bin/env python3
"""What the run made, for the run summary.

    python3 pipeline/summary.py >> "$GITHUB_STEP_SUMMARY"

Kept as a script rather than a heredoc inside the workflow: a heredoc whose body starts at
column zero ends the YAML block scalar it sits in, and GitHub then refuses the whole workflow.
"""
import json
import subprocess
from pathlib import Path

VIDEOS = ('out/reel.mp4', 'out/plate.mp4', 'out/band/esrgan_strip_1080x960.mp4')


def dur(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                        '-of', 'csv=p=0', path], capture_output=True, text=True)
    return (r.stdout or '').strip()


def main():
    print('## Reaction reel\n')
    print('```')
    made = False
    for f in VIDEOS:
        p = Path(f)
        if p.is_file():
            made = True
            print('%-44s %8d KB  %ss' % (f, p.stat().st_size // 1024, dur(f)))
    if not made:
        print('nothing was encoded')
    print('```')

    err = Path('out/voice/voice_error.json')
    if err.is_file():
        e = json.loads(err.read_text(encoding='utf-8'))
        print('\n**The voice step stopped at line %s** on model %s, voice %s, exit %s.\n'
              % (e.get('line'), e.get('model'), e.get('voice'), e.get('exit')))

    seed = Path('out/band/lipsync-seed.json')
    if seed.is_file():
        k = json.loads(seed.read_text(encoding='utf-8'))
        print('\n**Lip-sync seed:** %s (%s, kernel %s). The same still, voice and seed give the '
              'same take.' % (k.get('seed'), k.get('model'), k.get('kernel')))

    clip = Path('out/clip.json')
    if clip.is_file():
        k = json.loads(clip.read_text(encoding='utf-8'))['clip']
        print('\n**Clip:** %s, %s, %s, %s' % (k['id'], k['creator'], k['licence'], k['source_url']))
        print('\n**Credit on the frame:** %s' % json.loads(clip.read_text(encoding='utf-8'))['credit'])

    script = Path('out/script.json')
    if script.is_file():
        s = json.loads(script.read_text(encoding='utf-8'))
        w = s.get('words') or {}
        print('\n**%s** (%s, %s), %s words in all\n'
              % (s['title'], s['dish'], s['country'], w.get('total', '?')))
        if s.get('model'):
            fb = ', FALLBACK: the default %s was unavailable' % s.get('model_default') \
                if s.get('model_default') and s['model'] != s.get('model_default') else ''
            print('\n**Lines written by:** %s%s' % (s['model'], fb))
        for i, line in enumerate(s['lines'], 1):
            print('%d. %s' % (i, line['text']))
        if w.get('per_line'):
            print('\nwords per line: %s' % ', '.join(str(x) for x in w['per_line']))


if __name__ == '__main__':
    main()
