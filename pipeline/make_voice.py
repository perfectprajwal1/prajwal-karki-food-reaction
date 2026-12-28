#!/usr/bin/env python3
"""Voice the seven lines in one Gemini request and split the track back into lines.

    python3 pipeline/make_voice.py --script out/script.json --out out/voice
    python3 pipeline/make_voice.py --script out/script.json --out out/voice --from-wav saved.wav

One request per reel, not seven: the free tier counts requests, and seven of them for one reel is
what burns a whole day's cap on the first line. The seven lines go to Sadachbia as one script with
a clear pause between them, the returned track is split on those pauses, and the caption timings
come from the split, so the words on screen are timed against the audio that actually came back.

The split has to find exactly seven segments. A wrong count stops the run with the count and the
pauses it found: guessing which segment is which line would put the wrong caption on the picture,
which is worse than no reel.

--from-wav runs the same split and assembly against a track that is already on disk, so the path
can be tested without spending a request.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from common import (EXIT_EMPTY, audio_of, die, duration, gemini, read_json, run, say,
                    write_json)

MODEL = __import__('os').environ.get('GEMINI_TTS_MODEL') or 'gemini-2.5-flash-preview-tts'
VOICE = __import__('os').environ.get('GEMINI_TTS_VOICE') or 'Sadachbia'

LEAD = 0.5      # silence before the first line
TAIL = 0.9      # silence after the last
PAUSE = 0.9     # the pause asked for between lines, and what the split looks for

TONE = ('Say this in an excited, hungry, laughing Nepali voice, the way someone talks with a '
        'full plate in front of them. Keep every word exactly as written.')

# silence thresholds tried in order; the first that yields exactly seven segments wins
SILENCE_TRIES = ((-32, PAUSE), (-30, 0.6), (-38, 0.5), (-26, 0.4))


def speech(lines):
    """One request for the whole script."""
    script = '\n\n'.join(l['text'] for l in lines)
    prompt = ('Read the seven Nepali lines below VERBATIM, in order, one after another, with a '
              'clear pause of about one second between each line and nothing else spoken. The '
              'bracketed direction is delivery only and is never spoken.\n\n'
              '[DELIVERY ONLY, DO NOT SPEAK: %s]\n\n%s' % (TONE, script))
    body = {'contents': [{'parts': [{'text': prompt}]}],
            'generationConfig': {'responseModalities': ['AUDIO'],
                                 'speechConfig': {'voiceConfig': {
                                     'prebuiltVoiceConfig': {'voiceName': VOICE}}}}}
    return audio_of(gemini(MODEL, body, 'the seven lines in one voice call'))


def pcm_to_wav(pcm, out):
    run(['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', '24000', '-ac', '1', '-i', '-', str(out)],
        input=pcm)
    return out


def silences(wav, noise_db, min_s):
    r = subprocess.run(['ffmpeg', '-v', 'info', '-i', str(wav), '-af',
                        'silencedetect=noise=%ddB:d=%.2f' % (noise_db, min_s), '-f', 'null', '-'],
                       capture_output=True, text=True)
    text = (r.stderr or '') + (r.stdout or '')
    starts = [float(m) for m in re.findall(r'silence_start: ([\d.]+)', text)]
    ends = [float(m) for m in re.findall(r'silence_end: ([\d.]+)', text)]
    return starts, ends


def split(wav, n):
    """The speech segments between silences, as (start, end) pairs, or a loud failure."""
    total = duration(wav)
    tried = []
    for noise_db, min_s in SILENCE_TRIES:
        starts, ends = silences(wav, noise_db, min_s)
        cuts = []
        for i, s in enumerate(starts):
            e = ends[i] if i < len(ends) else total
            cuts.append((s, e))
        # speech sits between the end of one silence and the start of the next
        segs = []
        prev = 0.0
        for s, e in cuts:
            if s - prev > 0.15:
                segs.append((prev, s))
            prev = max(prev, e)
        if total - prev > 0.15:
            segs.append((prev, total))
        tried.append((noise_db, min_s, len(segs)))
        if len(segs) == n:
            say('split on %d dB / %.2fs pauses: %d segments' % (noise_db, min_s, len(segs)))
            return segs, (noise_db, min_s)
    die('the voice track split into %s segments and there are %d lines. The pauses found: %s. '
        'Nothing is guessed from that.'
        % (', '.join(str(t[2]) for t in tried), n,
           '; '.join('%d dB / %.2fs gave %d' % t for t in tried)), EXIT_EMPTY)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--script', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--from-wav', default='', help='skip the request and split a saved track')
    a = ap.parse_args()

    script = read_json(a.script)
    lines = script['lines']
    if len(lines) != 7:
        die('the script has %d lines, and the voice step wants 7' % len(lines), 2)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    raw = out / 'raw.wav'

    if a.from_wav:
        src = Path(a.from_wav)
        if not src.is_file():
            die('there is no %s to split' % src, 2)
        say('splitting %s instead of calling the voice model' % src.name)
        run(['ffmpeg', '-v', 'error', '-y', '-i', str(src), '-ar', '24000', '-ac', '1', str(raw)])
    else:
        say('voicing 7 lines in one call on %s with %s' % (MODEL, VOICE))
        try:
            pcm_to_wav(speech(lines), raw)
        except SystemExit as e:
            write_json(out / 'voice_error.json',
                       {'model': MODEL, 'voice': VOICE, 'line': 'one call for all seven',
                        'exit': e.code if isinstance(e.code, int) else str(e.code)})
            raise

    segs, used = split(raw, len(lines))
    raw_total = duration(raw)

    placed = []
    for i, ((s, e), line) in enumerate(zip(segs, lines), 1):
        placed.append({'i': i, 'text': line['text'], 'beat': line.get('beat', ''),
                       'start': round(s + LEAD, 3), 'end': round(e + LEAD, 3),
                       'dur': round(e - s, 3), 'wav': ''})
        say('L%d %.2fs (%.2f to %.2f) %s' % (i, e - s, s + LEAD, e + LEAD, line['text'][:40]))

    total = round(raw_total + LEAD + TAIL, 3)
    voice = out / 'voice.wav'
    # the track the reel is cut to: the model's own pauses kept, one lead and one tail added
    run(['ffmpeg', '-v', 'error', '-y', '-i', str(raw), '-af',
         'adelay=%d|%d,apad=pad_dur=%.3f,atrim=0:%.3f,loudnorm=I=-16:TP=-1.5:LRA=11'
         % (int(LEAD * 1000), int(LEAD * 1000), TAIL, total),
         '-ar', '48000', '-ac', '2', str(voice)])

    got = duration(voice)
    if abs(got - total) > 0.25:
        die('the voice track came out %.2fs against %.2fs planned' % (got, total))

    write_json(out / 'timeline.json', {'total': total, 'lead': LEAD, 'tail': TAIL,
                                       'split': {'noise_db': used[0], 'min_silence_s': used[1],
                                                 'segments': len(segs)},
                                       'voice': str(voice), 'lines': placed})
    say('voice track %s, %.2fs, %d lines from one request' % (voice, got, len(placed)))
    print('VOICE_TOTAL=%.3f' % total, flush=True)


if __name__ == '__main__':
    sys.exit(main())
