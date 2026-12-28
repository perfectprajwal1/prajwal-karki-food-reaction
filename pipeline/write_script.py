#!/usr/bin/env python3
"""Write the seven spoken lines from the rules and the frames of the chosen clip.

    python3 pipeline/write_script.py --clip-json out/clip.json --frames out/frames --out out/script.json

The rules come from docs/script-rules.md, the same file pk keeps, so the prompt and the document
cannot drift apart. The frames are sent with the prompt because rule 5 is about the picture: the
writer is told to name only what those frames show, and a line that invents a dish the clip does
not contain fails the run.

A bad answer gets one repair attempt with the exact faults listed. A quota stop ends the run with
exit 3 and a line the workflow prints, never a retry loop.
"""
import argparse
import base64
import json
import re
import sys
from pathlib import Path

from common import (EXIT_EMPTY, ROOT, die, gemini, read_json, say, text_of, write_json)

MODEL = __import__('os').environ.get('GEMINI_TEXT_MODEL', 'gemini-2.5-flash')
HOOK = 'अम्बो बबाल'
DASHES = ('-', '–', '—', '―')
MAX_LINE = 95


def rules():
    p = ROOT / 'docs' / 'script-rules.md'
    if not p.is_file():
        die('there is no docs/script-rules.md, and the script is written from it', 2)
    return p.read_text()


def frames_prompt(files):
    return [{'inlineData': {'mimeType': 'image/jpeg',
                            'data': base64.b64encode(f.read_bytes()).decode()}} for f in files]


def build_prompt(clip, credit, nframes):
    return (
        'You write the seven spoken lines for a Nepali food reaction reel. '
        'The man in the reel is reacting on camera to the clip these frames come from.\n\n'
        'The rules, exactly as they must be followed:\n\n%s\n\n'
        'This clip: %s. Country: %s. Creator: %s. Licence: %s. '
        'The %d frames that follow are in order from the clip.\n\n'
        'Return JSON only, no prose and no code fence, in this shape:\n'
        '{"title": "short reel title", "dish": "the dish as the clip shows it", '
        '"country": "the dish\'s country", "lines": [{"text": "one spoken line", '
        '"beat": "what is on screen under this line"}]}\n\n'
        'Hard requirements: exactly 7 entries in "lines"; the first line starts with "%s!"; '
        'no dashes of any kind; Devanagari Nepali with the odd English word; '
        'the last two lines are the money joke then the closing joke; '
        'every food, every object and every action a line mentions must be visible in the frames. '
        'Lines are spoken, not written: short, and funny rather than descriptive.'
        % (rules(), clip['dish'], clip['country'], clip['creator'], clip['licence'], nframes, HOOK)
    )


def parse(text):
    t = text.strip()
    t = re.sub(r'^```(?:json)?\s*', '', t)
    t = re.sub(r'\s*```$', '', t)
    i, j = t.find('{'), t.rfind('}')
    if i < 0 or j < 0:
        die('the writer answered without a JSON object: %s' % t[:300], EXIT_EMPTY)
    try:
        return json.loads(t[i:j + 1])
    except json.JSONDecodeError as e:
        die('the writer answered with broken JSON (%s): %s' % (e, t[:300]), EXIT_EMPTY)


def faults(obj):
    out = []
    lines = obj.get('lines')
    if not isinstance(lines, list) or len(lines) != 7:
        out.append('there are %s lines, and there must be exactly 7'
                   % (len(lines) if isinstance(lines, list) else 'no'))
        return out
    for i, ln in enumerate(lines):
        text = (ln.get('text') if isinstance(ln, dict) else str(ln)) or ''
        text = text.strip()
        if not text:
            out.append('line %d is empty' % (i + 1))
            continue
        if len(text) > MAX_LINE:
            out.append('line %d is %d characters, over the %d a spoken line can carry'
                       % (i + 1, len(text), MAX_LINE))
        if any(d in text for d in DASHES):
            out.append('line %d has a dash, and rule 8 forbids dashes anywhere: %s' % (i + 1, text))
        if i == 0 and not text.startswith(HOOK):
            out.append('line 1 must open with "%s": %s' % (HOOK, text))
    for key in ('title', 'dish', 'country'):
        if not (obj.get(key) or '').strip():
            out.append('"%s" is missing' % key)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--clip-json', required=True)
    ap.add_argument('--frames', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()

    picked = read_json(a.clip_json)
    clip = picked['clip']
    files = sorted(Path(a.frames).glob('*.jpg'))
    if len(files) < 4:
        die('only %d frames in %s; the writer cannot see the clip' % (len(files), a.frames), 2)

    parts = [{'text': build_prompt(clip, picked['credit'], len(files))}] + frames_prompt(files)
    body = {'contents': [{'parts': parts}],
            'generationConfig': {'temperature': 0.9, 'responseMimeType': 'application/json'}}

    say('asking %s for the seven lines from %d frames' % (MODEL, len(files)))
    data = gemini(MODEL, body, 'the script')
    obj = parse(text_of(data))
    bad = faults(obj)

    if bad:
        say('the first answer did not hold the rules (%d faults), one repair attempt' % len(bad))
        body['contents'].append({'role': 'model', 'parts': [{'text': json.dumps(obj, ensure_ascii=False)}]})
        body['contents'].append({'role': 'user', 'parts': [{'text':
            'That answer breaks the rules in these ways:\n- ' + '\n- '.join(bad) +
            '\n\nReturn the corrected JSON only, same shape, exactly 7 lines.'}]})
        obj = parse(text_of(gemini(MODEL, body, 'the script repair')))
        bad = faults(obj)
        if bad:
            die('the writer could not follow the rules: %s' % '; '.join(bad), EXIT_EMPTY)

    obj['lines'] = [{'text': (l['text'] if isinstance(l, dict) else str(l)).strip(),
                     'beat': ((l.get('beat') if isinstance(l, dict) else '') or '').strip()}
                    for l in obj['lines']]
    obj['clip_id'] = clip['id']
    obj['credit'] = picked['credit']
    write_json(a.out, obj)

    say('script: %s (%s, %s)' % (obj['title'], obj['dish'], obj['country']))
    for i, l in enumerate(obj['lines'], 1):
        say('%d. %s' % (i, l['text']))
    print('SCRIPT_OK=' + a.out, flush=True)


if __name__ == '__main__':
    sys.exit(main())
