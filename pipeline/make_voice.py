#!/usr/bin/env python3
"""Voice the seven lines with Gemini Sadachbia and lay them on one track.

    python3 pipeline/make_voice.py --script out/script.json --out out/voice

One request per line, like the Khabar Minute reels: a per-line request is what lets the delivery
carry the emotion, and it gives the exact length of each line for the captions. The lines are then
placed on a single 48 kHz track with a fixed lead, a gap between lines and a short tail, and that
track is what the lip-sync renders against and what the reel is cut to.
"""
import argparse
import json
import sys
from pathlib import Path

from common import (EXIT_EMPTY, ROOT, audio_of, die, duration, gemini, read_json, run, say,
                    write_json)

MODEL = __import__('os').environ.get('GEMINI_TTS_MODEL') or 'gemini-2.5-flash-preview-tts'
VOICE = __import__('os').environ.get('GEMINI_TTS_VOICE', 'Sadachbia')

LEAD = 0.5      # before the first line
GAP = 0.45      # between lines
TAIL = 1.1      # after the last line

TONE = ('Say this in an excited, hungry, laughing Nepali voice, the way someone talks with a '
        'full plate in front of them. Keep every word exactly as written.')


def speech(text):
    prompt = ('Read the following Nepali line VERBATIM. The bracketed direction is delivery only '
              'and is never spoken.\n\n[DELIVERY ONLY, DO NOT SPEAK: %s]\n%s' % (TONE, text))
    body = {'contents': [{'parts': [{'text': prompt}]}],
            'generationConfig': {'responseModalities': ['AUDIO'],
                                 'speechConfig': {'voiceConfig': {
                                     'prebuiltVoiceConfig': {'voiceName': VOICE}}}}}
    return audio_of(gemini(MODEL, body, 'line %r' % text[:24]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--script', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()

    script = read_json(a.script)
    lines = script['lines']
    if len(lines) != 7:
        die('the script has %d lines, and the voice step wants 7' % len(lines), 2)

    say('voicing %d lines on %s with %s' % (len(lines), MODEL, VOICE))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    placed, t = [], LEAD
    for i, line in enumerate(lines, 1):
        wav = out / ('L%d.wav' % i)
        d = duration(wav) if wav.is_file() else 0.0
        if d > 0.2:
            say('L%d already recorded, reusing %.2fs' % (i, d))
        else:
            try:
                pcm = speech(line['text'])
            except SystemExit as e:
                # The log is not always reachable; the failure is also written next to the voice
                # so the run summary can say which model, which voice and which line it died on.
                write_json(out / 'voice_error.json',
                           {'model': MODEL, 'voice': VOICE, 'line': i, 'text': line['text'],
                            'exit': e.code if isinstance(e.code, int) else str(e.code)})
                raise
            run(['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', '24000', '-ac', '1',
                 '-i', '-', str(wav)], input=pcm)
            d = duration(wav)
        if d <= 0.2:
            die('line %d came back as %.2fs of audio' % (i, d), EXIT_EMPTY)
        placed.append({'i': i, 'text': line['text'], 'beat': line.get('beat', ''),
                       'start': round(t, 3), 'end': round(t + d, 3), 'dur': round(d, 3),
                       'wav': str(wav)})
        say('L%d %.2fs (%.2f to %.2f) %s' % (i, d, t, t + d, line['text'][:40]))
        t = t + d + GAP

    total = round(placed[-1]['end'] + TAIL, 3)
    parts, mix = [], []
    for k, p in enumerate(placed):
        ms = int(round(p['start'] * 1000))
        parts.append('[%d:a]aresample=48000,adelay=%d|%d[a%d]' % (k, ms, ms, k))
        mix.append('[a%d]' % k)
    fc = ';'.join(parts) + ';' + ''.join(mix) + \
        'amix=inputs=%d:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,apad=whole_dur=%.3f,atrim=0:%.3f[a]' \
        % (len(placed), total, total)
    voice = out / 'voice.wav'
    cmd = ['ffmpeg', '-v', 'error', '-y']
    for p in placed:
        cmd += ['-i', p['wav']]
    run(cmd + ['-filter_complex', fc, '-map', '[a]', '-ar', '48000', '-ac', '2', str(voice)])

    got = duration(voice)
    if abs(got - total) > 0.2:
        die('the voice track came out %.2fs against %.2fs planned' % (got, total))
    write_json(out / 'timeline.json', {'total': total, 'lead': LEAD, 'gap': GAP, 'tail': TAIL,
                                       'voice': str(voice), 'lines': placed})
    say('voice track %s, %.2fs, %d lines' % (voice, got, len(placed)))
    print('VOICE_TOTAL=%.3f' % total, flush=True)


if __name__ == '__main__':
    sys.exit(main())
