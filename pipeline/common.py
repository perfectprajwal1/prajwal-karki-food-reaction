"""Shared helpers: the Gemini call with its quota rule, ffmpeg/ffprobe, and the small file bits.

The key is read from a private file (or GEMINI_API_KEY) and is never printed. A quota answer
stops the run with a named exit code instead of being retried until the workflow's timeout:
pk's rule is "stop at the limit and say so".
"""
import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEMINI_KEY_FILE = os.environ.get('GEMINI_KEY_FILE', '/home/sandbox/.vault/gemini-api-key/password')
API = 'https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent'

# Exit codes the workflow turns into a readable message.
EXIT_ARG = 2
EXIT_QUOTA = 3
EXIT_EMPTY = 4

_QUOTA_WAITS = (25, 75)


def die(msg, code=1):
    """One clear line on stderr, then a non-zero exit. The run log is the only reader."""
    print('reel: ' + msg, file=sys.stderr, flush=True)
    raise SystemExit(code)


def say(msg):
    print('reel: ' + msg, flush=True)


def key():
    k = (os.environ.get('GEMINI_API_KEY') or '').strip()
    if not k:
        p = Path(GEMINI_KEY_FILE)
        if not p.is_file():
            die('no GEMINI_API_KEY and no key file at %s' % p, EXIT_ARG)
        k = p.read_text().strip()
    if not k:
        die('the Gemini key file is empty', EXIT_ARG)
    return k


def _post(model, body):
    req = urllib.request.Request(API % model, data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json',
                                          'x-goog-api-key': key()}, method='POST')
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def gemini(model, body, what):
    """One call, quota answered by stopping. A transient 5xx gets one more try, nothing more."""
    for attempt, wait in enumerate((0,) + _QUOTA_WAITS):
        if wait:
            say('%s hit the free-tier limit, waiting %ds before one more try' % (what, wait))
            time.sleep(wait)
        try:
            return _post(model, body)
        except urllib.error.HTTPError as e:
            detail = (e.read() or b'')[:400].decode('utf-8', 'replace')
            if e.code == 429:
                if attempt == len(_QUOTA_WAITS):
                    die('%s stopped at the Gemini free-tier limit (429 RESOURCE_EXHAUSTED). '
                        'Nothing was retried past it. %s' % (what, detail), EXIT_QUOTA)
                continue
            if 500 <= e.code < 600 and attempt == 0:
                say('%s got %s from Gemini, trying once more' % (what, e.code))
                continue
            die('%s failed %s: %s' % (what, e.code, detail))
        except urllib.error.URLError as e:
            if attempt == 0:
                say('%s could not reach Gemini (%s), trying once more' % (what, e.reason))
                continue
            die('%s could not reach Gemini: %s' % (what, e.reason))
    die('%s never answered' % what, EXIT_EMPTY)


def gemini_fallback(primary, fallback, body, what):
    """Ask `primary`; if that model is unavailable, ask `fallback` once. Returns (model, data).

    Only the writer uses this, and only for a model that is down: a 503 on a model under load is
    not our bug and not a reason to lose the run. A quota stop (429) is never retried on another
    model, because there the key is the limit, not the model. The model that answered is returned
    so the script and the run summary can say whose lines these are.
    """
    try:
        return primary, gemini(primary, body, what)
    except SystemExit as e:
        if not fallback or fallback == primary or e.code != 1:
            raise
        say('%s: %s did not answer, asking %s once instead' % (what, primary, fallback))
        return fallback, gemini(fallback, body, what)


def text_of(data):
    out = []
    for cand in data.get('candidates') or []:
        for p in (cand.get('content') or {}).get('parts') or []:
            if p.get('text'):
                out.append(p['text'])
    return ''.join(out)


def audio_of(data):
    parts = []
    for cand in data.get('candidates') or []:
        for p in (cand.get('content') or {}).get('parts') or []:
            inline = p.get('inlineData') or {}
            if inline.get('data'):
                parts.append(base64.b64decode(inline['data']))
    if not parts:
        die('the voice model returned no audio: %s' % json.dumps(data)[:300], EXIT_EMPTY)
    return b''.join(parts)


def run(cmd, **kw):
    # ffmpeg takes raw PCM on stdin, so bytes input must not go through text mode.
    if isinstance(kw.get('input'), (bytes, bytearray)):
        kw.setdefault('text', False)
        r = subprocess.run(cmd, capture_output=True, **kw)
    else:
        r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        err = r.stderr or r.stdout or ''
        if isinstance(err, bytes):
            err = err.decode('utf-8', 'replace')
        die('%s failed: %s' % (cmd[0], err.strip()[-600:]))
    return r


def probe(path):
    """(duration, width, height), or (0, 0, 0) when there is no usable video stream."""
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                        '-show_entries', 'stream=width,height:format=duration',
                        '-of', 'json', str(path)], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout or '{}')
        st = (d.get('streams') or [{}])[0]
        return (float((d.get('format') or {}).get('duration') or 0),
                int(st.get('width') or 0), int(st.get('height') or 0))
    except Exception:
        return 0.0, 0, 0


def duration(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                        '-of', 'csv=p=0', str(path)], capture_output=True, text=True)
    try:
        return float((r.stdout or '').strip())
    except ValueError:
        return 0.0


def repo_path(p):
    """A manifest path is relative to the repository, never to the shell's cwd."""
    q = Path(p)
    return q if q.is_absolute() else (ROOT / q)


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n')
