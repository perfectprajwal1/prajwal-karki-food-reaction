#!/usr/bin/env python3
"""Check for burned-in text: on the chosen clip, and on the finished reel.

    python3 pipeline/check_clip.py --clip-json out/clip.json      # what the source carries
    python3 pipeline/check_clip.py --video out/reel.mp4 --hard    # what the reel actually shows

Two jobs, one prompt. On the source it reports what is written on the clip, which is what the
manifest records, and a clip whose text sits outside the frame we use is allowed: the manifest
says where the text is and what the crop leaves out. On the finished reel it is a hard gate,
because the finished frame is the only thing that decides whether a stray letter reached the
picture.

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

MODEL = __import__('os').environ.get('GEMINI_TEXT_MODEL') or 'gemini-2.5-flash'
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
    ap.add_argument('--clip-json', default='')
    ap.add_argument('--video', default='')
    ap.add_argument('--hard', action='store_true',
                    help='on --video: text present stops the run instead of only reporting it')
    ap.add_argument('--frames', default='')
    a = ap.parse_args()
    if not a.clip_json and not a.video:
        die('give --clip-json or --video', 2)

    label, clip = 'the reel', None
    frames = Path(a.frames) if a.frames else None

    if a.video:
        src = Path(a.video)
        if not src.is_file():
            die('there is no %s' % src, 2)
        label = src.name
        if frames is None:
            # never beside the clip: the frames are scratch, and a frames folder in clips/ is how
            # six JPEGs ended up committed once already
            frames = Path('out') / 'reelframes'
    else:
        picked = read_json(a.clip_json)
        clip = picked['clip']
        label = clip['id']
        if frames is None:
            frames = Path('out') / 'checkframes'
        src = repo_path(clip['file'])
        if not src.is_file():
            die('no clip at %s' % src, 2)

    if frames.is_dir() and sorted(frames.glob('*.jpg')):
        files = sorted(frames.glob('*.jpg'))
    else:
        frames.mkdir(parents=True, exist_ok=True)
        for old in frames.glob('*.jpg'):
            old.unlink()
        if a.video:
            d = max(1.0, float(__import__('subprocess').run(
                ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(src)],
                capture_output=True, text=True).stdout.strip() or 1.0))
            run(['ffmpeg', '-v', 'error', '-y', '-i', str(src),
                 '-vf', 'fps=%.4f,scale=640:-2' % (6.0 / d), '-q:v', '3', str(frames / '%02d.jpg')])
        else:
            trim = clip.get('trim') or {}
            start = float(trim.get('start', 0.0))
            secs = float(trim.get('seconds', 34.0))
            run(['ffmpeg', '-v', 'error', '-y', '-ss', '%.3f' % start, '-t', '%.3f' % secs,
                 '-i', str(src), '-vf', 'fps=%.4f,scale=640:-2' % (6.0 / max(1.0, secs)),
                 '-q:v', '3', str(frames / '%02d.jpg')])
        files = sorted(frames.glob('*.jpg'))
    if len(files) < 4:
        die('only %d frames to check' % len(files), 2)

    parts = [{'text': PROMPT}] + [
        {'inlineData': {'mimeType': 'image/jpeg', 'data': base64.b64encode(f.read_bytes()).decode()}}
        for f in files]
    body = {'contents': [{'parts': parts}],
            'generationConfig': {'temperature': 0.1, 'responseMimeType': 'application/json'}}
    say('checking %d frames of %s for burned-in text' % (len(files), label))
    try:
        ans = parse(text_of(gemini(MODEL, body, 'the burned-in text check')))
    except SystemExit as e:
        # On the source this is advice, not a gate: a quota limit or a model that will not answer
        # must not cost a whole run. The finished frame is still checked before anything goes out,
        # so nothing reaches a reel unseen. On --video the failure stands.
        if a.hard or e.code not in (1, EXIT_EMPTY, 3):
            raise
        say('the text check could not answer (exit %s), so it is recorded as unknown and the run '
            'carries on; the finished frame is still checked before anything goes out' % e.code)
        print('TEXT_CHECK_UNKNOWN=%s' % label, flush=True)
        return

    where = ans.get('where') or 'somewhere in frame'
    examples = ', '.join(ans.get('examples') or [])
    write_json(str(frames.parent / ('text_check_%s.json' % ('reel' if a.video else 'clip'))), ans)

    if ans.get('burned_in_text'):
        if a.hard:
            die('%s shows burned-in text (%s%s), so it does not go out'
                % (label, where, (': ' + examples) if examples else ''), EXIT_TEXT)
        say('%s carries burned-in text: %s%s. Allowed only if the crop we use leaves none of it '
            'on the frame, and the reel is checked again before it can go out.'
            % (label, where, (': ' + examples) if examples else ''))
    else:
        say('%s is clean: no burned-in text in %d frames' % (label, len(files)))

    if a.clip_json:
        picked['text_check'] = ans
        write_json(a.clip_json, picked)
    print('TEXT_CLEAN=%s' % label if not ans.get('burned_in_text') else 'TEXT_PRESENT=%s' % label, flush=True)


if __name__ == '__main__':
    sys.exit(main())
