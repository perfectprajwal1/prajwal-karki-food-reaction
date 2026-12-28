#!/usr/bin/env python3
"""Check the chosen clip for burned-in text before anything is built from it.

    python3 pipeline/check_clip.py --clip-json out/clip.json

A clip with its own captions, subtitles, a subscribe card or a channel watermark baked into the
picture is not eligible, however good the food looks: those words end up on the finished reel
under pk's Nepali captions, and one of them reaching the Khabar Minute channel is the kind of
mistake that cannot be taken back.

The check samples six frames across the cut and asks Gemini what is written on them. It fails
closed: text present, or an answer that cannot be read, stops the run. The manifest records the
same fact per clip so a clip is only in the pool at all if it was checked once by eye too.
"""
import argparse
import base64
import json
import re
import sys
from pathlib import Path

from common import (EXIT_EMPTY, die, gemini, read_json, repo_path, run, say, text_of, write_json)

MODEL = __import__('os').environ.get('GEMINI_TEXT_MODEL', 'gemini-2.5-flash')
EXIT_TEXT = 5
PROMPT = (
    'These frames are from one video clip. Look at every frame, especially the lower third and '
    'the top and bottom edges, and answer one question: does the picture itself carry any '
    'burned-in text? That means captions, subtitles, a subscribe or like card, a channel name, '
    'a logo with words, or a watermark with letters. Text that is part of the scene, such as a '
    'sign in a shop far in the background, is not what this is about, but say so if it is large '
    'and legible.\n\n'
    'Answer with JSON only, no prose and no code fence: '
    '{"burned_in_text": true or false, "where": "where it sits in the frame", '
    '"examples": ["the words you can read, up to four"]}'
)


def parse(text):
    t = re.sub(r'^```(?:json)?\s*', '', text.strip())
    t = re.sub(r'\s*```$', '', t)
    i, j = t.find('{'), t.rfind('}')
    if i < 0 or j < 0:
        die('the check answered without JSON: %s' % t[:300], EXIT_EMPTY)
    try:
        return json.loads(t[i:j + 1])
    except json.JSONDecodeError:
        die('the check answered with broken JSON: %s' % t[:300], EXIT_EMPTY)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--clip-json', required=True)
    ap.add_argument('--frames', default='')
    a = ap.parse_args()

    picked = read_json(a.clip_json)
    clip = picked['clip']
    if clip.get('burned_in_text') is True:
        die('%s is recorded in the manifest as carrying burned-in text, so it cannot be used'
            % clip['id'], EXIT_TEXT)

    frames = Path(a.frames) if a.frames else Path(a.clip_json).parent / 'checkframes'
    if a.frames and sorted(frames.glob('*.jpg')):
        files = sorted(frames.glob('*.jpg'))
    else:
        trim = clip.get('trim') or {}
        start = float(trim.get('start', 0.0))
        secs = float(trim.get('seconds', 34.0))
        src = repo_path(clip['file'])
        if not src.is_file():
            die('no clip at %s' % src, 2)
        frames.mkdir(parents=True, exist_ok=True)
        for old in frames.glob('*.jpg'):
            old.unlink()
        run(['ffmpeg', '-v', 'error', '-y', '-ss', '%.3f' % start, '-t', '%.3f' % secs, '-i', str(src),
             '-vf', 'fps=%.4f,scale=640:-2' % (6.0 / max(1.0, secs)), '-q:v', '3', str(frames / '%02d.jpg')])
        files = sorted(frames.glob('*.jpg'))
    if len(files) < 4:
        die('only %d frames to check' % len(files), 2)

    parts = [{'text': PROMPT}] + [
        {'inlineData': {'mimeType': 'image/jpeg', 'data': base64.b64encode(f.read_bytes()).decode()}}
        for f in files]
    body = {'contents': [{'parts': parts}],
            'generationConfig': {'temperature': 0.1, 'responseMimeType': 'application/json'}}
    say('checking %d frames of %s for burned-in text' % (len(files), clip['id']))
    ans = parse(text_of(gemini(MODEL, body, 'the burned-in text check')))

    picked['text_check'] = ans
    write_json(a.clip_json, picked)

    if ans.get('burned_in_text'):
        die('%s carries burned-in text (%s%s), so it is not eligible. Take it out of the pool '
            'or cut a stretch that has none.'
            % (clip['id'], ans.get('where') or 'somewhere in frame',
               (': ' + ', '.join(ans.get('examples') or [])) if ans.get('examples') else ''),
            EXIT_TEXT)
    say('%s is clean: no burned-in text in %d frames' % (clip['id'], len(files)))
    print('TEXT_CLEAN=' + clip['id'], flush=True)


if __name__ == '__main__':
    sys.exit(main())
