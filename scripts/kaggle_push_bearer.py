#!/usr/bin/env python3
"""Push the tutorial's lip-sync notebook to Kaggle on a bearer token, wait, collect the band.

    KAGGLE_API_TOKEN=... python3 scripts/kaggle_push_bearer.py wait \
        tutorial/photo.jpg tutorial/voice/ep03-narration.mp3 tutorial/band/ep03 --max-wait-min 110

This is the step .github/workflows/auto-reel.yml.disabled calls at step 5, and the step the
tutorial workflow calls. It exists because a runner has no kaggle.json: the only credential is
the KAGGLE_API_TOKEN repo secret, sent as an Authorization: Bearer header. Nothing is read
from ~/.kaggle.

The contract, as step 5 uses it: "wait STILL AUDIO OUTDIR --max-wait-min N".

    wait     if a session is already queued or running AND it is rendering this narration with
             this seed, adopt it and wait for that one rather than putting a second GPU job on
             the account; otherwise push the notebook with the still and the audio inlined. The
             narration hash decides, not the length: a band that mouths different words can be
             the same length as ours, and it would arrive as a finished reel with nothing to
             warn anyone. Then poll the status until it completes, download what the kernel
             wrote into OUTDIR, and check the band against the narration.
    status   print the session's status and nothing else.
    collect  download the outputs of the last session into OUTDIR and check the band.

OUTDIR afterwards holds esrgan_strip_1080x960.mp4 (the 1080x960 face band the compositor
eats) plus every other .mp4 and .txt the kernel wrote, lipsync.mp4 and lipsync-source.txt
included.

Exit codes: 0 the band is in OUTDIR. 2 a bad argument or a missing token. 3 the session
failed, or the band is missing or does not match the narration. 4 Kaggle would not answer.

It never cancels a session and never starts a second one. A queue wait that runs past
--max-wait-min is left alone, and the next run adopts that session: cancelling would spend the
GPU slot and lose the render.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = 'https://www.kaggle.com/api/v1'
ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / 'kaggle' / 'lipsync_template.py'
DEFAULT_KERNEL = 'prajwalkarkipk/khabar-tutorial-lipsync'
STRIP = 'esrgan_strip_1080x960.mp4'
STRIP_W, STRIP_H = 1080, 960
POLL_S = 20
SOURCE_CAP = 950_000          # the kernel source travels in a JSON body capped at 1 MB
BUSY = ('queued', 'running')
DONE = ('complete',)
DEAD = ('error', 'failed', 'cancelacknowledged', 'canceled', 'cancelled')


def fail(msg, code=1):
    """One clear line, then a non-zero exit: the runner's log is the only reader."""
    print('kaggle_push_bearer: ' + msg, file=sys.stderr, flush=True)
    raise SystemExit(code)


_TOKEN = []


def token():
    if not _TOKEN:
        v = os.environ.get('KAGGLE_API_TOKEN', '').strip()
        if not v:
            fail('no KAGGLE_API_TOKEN in the environment, and there is no kaggle.json on a runner', 2)
        _TOKEN.append(v)
    return _TOKEN[0]


def kernel():
    ref = (os.environ.get('KAGGLE_KERNEL') or DEFAULT_KERNEL).strip()
    owner, _, slug = ref.partition('/')
    if not owner or not slug:
        fail('KAGGLE_KERNEL must be owner/slug, not %r' % ref, 2)
    return owner, slug


def call(path, method='GET', body=None, timeout=300):
    """(http status, parsed json or the error text). Never raises for an http error."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, method=method, data=data,
                                 headers={'Authorization': 'Bearer ' + token(),
                                          'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read()
            return r.status, (json.loads(payload or b'{}') if payload else {})
    except urllib.error.HTTPError as e:
        return e.code, (e.read() or b'')[:600].decode('utf-8', 'replace')
    except urllib.error.URLError as e:
        fail('kaggle did not answer: %s' % e.reason, 4)


def status():
    owner, slug = kernel()
    code, ans = call('/kernels/status?userName=%s&kernelSlug=%s' % (owner, slug))
    if code == 200 and isinstance(ans, dict):
        return (ans.get('status') or 'unknown').lower()
    if code in (403, 404):
        return 'none'         # a notebook that does not exist yet answers 403, not 404
    fail('status answered %s: %s' % (code, str(ans)[:200]), 4)


def squeeze(audio, kbps):
    """Mono 16 kHz opus, the same recipe push_lipsync.py uses, when the audio is too big inline."""
    out = Path('/tmp') / (Path(audio).stem + '.ogg')
    r = subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(audio), '-ac', '1', '-ar', '16000',
                        '-c:a', 'libopus', '-b:a', '%dk' % int(kbps), str(out)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        fail('ffmpeg could not re-encode %s: %s' % (audio, (r.stderr or '').strip()[:200]), 2)
    return out.read_bytes()


def build(still, audio, kbps, seed):
    """The kernel source, plus the sha256 of the exact narration bytes inlined in it."""
    tpl = TEMPLATE.read_text()
    photo64 = base64.b64encode(Path(still).read_bytes()).decode()

    def fill(data):
        return (tpl.replace('@@PHOTO@@', photo64)
                   .replace('@@AUDIO@@', base64.b64encode(data).decode())
                   .replace('@@AUDIOSHA@@', hashlib.sha256(data).hexdigest())
                   .replace('@@SEED@@', str(int(seed))))

    data = Path(audio).read_bytes()
    code = fill(data)
    if len(code) > SOURCE_CAP:
        data = squeeze(audio, kbps)
        print('kaggle_push_bearer: narration re-encoded to %d bytes to fit the source cap' % len(data),
              flush=True)
        code = fill(data)
    if len(code) > SOURCE_CAP:
        fail('kernel source is %d bytes, over the cap; lower --audio-kbps' % len(code), 2)
    return code, hashlib.sha256(data).hexdigest()


def session_declared():
    """(narration sha256, seed) the kernel's latest pushed source says it is rendering, or None.

    Read from the pushed source rather than from the output directory: the output listing is
    paged and the declaration file sits behind hundreds of repository files, and the source is
    the same statement of intent that the running session was started from.
    """
    owner, slug = kernel()
    code, ans = call('/kernels/pull?userName=%s&kernelSlug=%s' % (owner, slug))
    if code != 200 or not isinstance(ans, dict):
        return None
    src = ((ans.get('blob') or {}).get('source') or '')
    m = re.search(r'AUDIO_B64\s*=\s*"([^"]+)"', src)
    s = re.search(r'^SEED\s*=\s*(\d+)', src, re.M)
    if not m:
        return None
    try:
        data = base64.b64decode(m.group(1))
    except Exception:
        return None
    return hashlib.sha256(data).hexdigest(), (int(s.group(1)) if s else None)


def push(code, title):
    owner, slug = kernel()
    body = {'slug': '%s/%s' % (owner, slug), 'newTitle': title, 'text': code,
            'language': 'python', 'kernelType': 'script', 'isPrivate': True,
            'enableGpu': True, 'enableTpu': False, 'enableInternet': True,
            'datasetDataSources': [], 'kernelDataSources': [], 'competitionDataSources': [],
            'modelDataSources': [], 'categoryIds': [], 'dockerImagePinningType': 'original'}
    http, ans = call('/kernels/push', 'POST', body)
    if http != 200:
        fail('push refused (%s): %s' % (http, str(ans)[:200]), 4)
    print('kaggle_push_bearer: pushed %s/%s, %.2f MB source' % (owner, slug, len(code) / 1e6),
          flush=True)


def say_adopted(st):
    print('kaggle_push_bearer: a session is already %s, so this run adopts it instead of pushing '
          'a second one; nothing is cancelled' % st, flush=True)


def wait_for(max_wait_min):
    """Poll until the session completes. Never cancels: a timeout leaves it for the next run."""
    t0 = time.time()
    limit = max_wait_min * 60
    while True:
        st = status()
        elapsed = int(time.time() - t0)
        print('kaggle_push_bearer: %s after %ds' % (st, elapsed), flush=True)
        if st in DONE:
            return elapsed
        if st in DEAD:
            owner, slug = kernel()
            fail('the session ended %s, so there is no band; the log is at '
                 'https://www.kaggle.com/code/%s/%s' % (st, owner, slug), 3)
        if elapsed >= limit:
            fail('%s after %d min, the limit; the session is left alone and not cancelled'
                 % (st, max_wait_min), 4)
        time.sleep(max(1, min(POLL_S, limit - elapsed)))


def collect(outdir):
    owner, slug = kernel()
    http, ans = call('/kernels/output?userName=%s&kernelSlug=%s' % (owner, slug))
    if http != 200 or not isinstance(ans, dict):
        fail('the output listing answered %s: %s' % (http, str(ans)[:200]), 3)
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    got = []
    for f in ans.get('files') or []:
        name = os.path.basename(f.get('fileName') or '')
        if not name.endswith(('.mp4', '.txt')):
            continue
        req = urllib.request.Request(f['url'], headers={'Authorization': 'Bearer ' + token()})
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            fail('downloading %s answered %s' % (name, e.code), 3)
        (out / name).write_bytes(data)
        got.append(name)
        print('kaggle_push_bearer: collected %s, %.2f MB' % (name, len(data) / 1e6), flush=True)
    if not got:
        fail('the session finished but wrote no mp4 or txt file', 3)
    return out


def probe(path):
    """(duration, width, height) or (0, 0, 0) when there is no usable video stream."""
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


def audio_duration(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                        '-of', 'csv=p=0', str(path)], capture_output=True, text=True)
    try:
        return float((r.stdout or '').strip() or 0)
    except ValueError:
        return 0.0


def note_seed(outdir, seed):
    """Write the seed next to the band so the run summary can name the take."""
    p = Path(outdir) / 'lipsync-seed.json'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({'seed': int(seed), 'model': 'SoulX-FlashHead lite',
                             'kernel': '%s/%s' % kernel()}, indent=1), encoding='utf-8')
    print('kaggle_push_bearer: seed %d written to %s' % (seed, p), flush=True)


def verify(strip, audio):
    """The band has to be the narration's own length, or the compositor refuses it."""
    if not Path(strip).is_file():
        fail('%s is not in the output, so there is no band' % STRIP, 3)
    bd, bw, bh = probe(strip)
    if bd <= 0 or bw == 0 or bh == 0:
        fail('%s has no usable video stream' % STRIP, 3)
    nd = audio_duration(audio)
    if nd and abs(bd - nd) > 0.25:
        fail('the band is %.2fs but the narration is %.2fs, so they would not line up'
             % (bd, nd), 3)
    if (bw, bh) != (STRIP_W, STRIP_H):
        print('kaggle_push_bearer: warning: the band is %dx%d, not %dx%d'
              % (bw, bh, STRIP_W, STRIP_H), flush=True)
    print('kaggle_push_bearer: band %s, %.2fs at %dx%d against a %.2fs narration'
          % (strip, bd, bw, bh, nd), flush=True)


def main():
    ap = argparse.ArgumentParser(description='Push the lip-sync notebook to Kaggle and collect '
                                             'the face band.')
    ap.add_argument('command', nargs='?', default='wait', choices=['wait', 'status', 'collect'])
    ap.add_argument('still', nargs='?', help='the portrait the band is rendered from')
    ap.add_argument('audio', nargs='?', help='the narration the mouth follows')
    ap.add_argument('outdir', nargs='?', help='where the band lands')
    ap.add_argument('--max-wait-min', type=int, default=200,
                    help='how long to wait for the session before giving up on it (never cancels)')
    ap.add_argument('--audio-kbps', default=os.environ.get('AUDIO_KBPS', '24'),
                    help='opus bitrate used only when the audio has to be re-encoded to fit')
    ap.add_argument('--title', default='khabar-tutorial-lipsync')
    ap.add_argument('--seed', type=int, default=1234,
                    help='lip-sync seed: the same still, voice and seed give the same band back')
    a = ap.parse_args()

    if a.command == 'status':
        print('kaggle_push_bearer: %s' % status())
        return

    for name in ('still', 'audio', 'outdir'):
        if not getattr(a, name):
            fail('%s needs a still, an audio file and an output directory' % a.command, 2)
    for p in (a.still, a.audio):
        if not Path(p).is_file():
            fail('there is no %s' % p, 2)

    if a.command == 'collect':
        out = collect(a.outdir)
        note_seed(out, a.seed)
        verify(out / STRIP, a.audio)
        return

    code, our_sha = build(a.still, a.audio, a.audio_kbps, a.seed)

    st = status()
    if st in BUSY:
        # A run that timed out left its session running, and the queue is the slow part: waiting
        # for the session already there is the same wait we would have had anyway, and it never
        # puts a second GPU job on the account. But only if it is making OUR band. Length is not
        # enough: a band that mouths different words can be the same length as ours, and it would
        # arrive as a finished reel with nothing to warn anyone. The narration hash and the seed
        # decide, and anything unreadable counts as not ours.
        theirs = session_declared()
        ours_ok = bool(theirs) and theirs[0] == our_sha and theirs[1] == a.seed
        if not ours_ok:
            if theirs:
                print('kaggle_push_bearer: the session that is %s is rendering another narration '
                      '(its sha %s, seed %s; ours %s, seed %d), so this run does not adopt it'
                      % (st, theirs[0][:12], theirs[1], our_sha[:12], a.seed), flush=True)
            else:
                print('kaggle_push_bearer: could not read what the session that is %s is rendering, '
                      'so this run does not adopt it' % st, flush=True)
        if not ours_ok:
            push(code, a.title)
            elapsed = wait_for(a.max_wait_min)
            out = collect(a.outdir)
            note_seed(out, a.seed)
            verify(out / STRIP, a.audio)
            print('kaggle_push_bearer: band=%s after %ds, seed %d'
                  % (out / STRIP, elapsed, a.seed), flush=True)
            return
        say_adopted(st)
        wait_for(a.max_wait_min)
        out = collect(a.outdir)
        bd = probe(out / STRIP)[0]
        nd = audio_duration(a.audio)
        if not nd or abs(bd - nd) <= 0.25:
            note_seed(out, a.seed)
            verify(out / STRIP, a.audio)
            print('kaggle_push_bearer: band=%s from the adopted session' % (out / STRIP), flush=True)
            return
        print('kaggle_push_bearer: the session that was running made a %.2fs band and this '
              'narration is %.2fs, so it belongs to another script; pushing our own now'
              % (bd, nd), flush=True)

    push(code, a.title)
    elapsed = wait_for(a.max_wait_min)
    out = collect(a.outdir)
    note_seed(out, a.seed)
    verify(out / STRIP, a.audio)
    print('kaggle_push_bearer: band=%s after %ds, seed %d' % (out / STRIP, elapsed, a.seed),
          flush=True)


if __name__ == '__main__':
    main()
