# Reaction reel run 20 failed

- commit: f1626bc67c6236bcedb43150a9b65391868f1686
- run: https://github.com/perfectprajwal1/prajwal-karki-food-reaction/actions/runs/52545042528
- at: 2026-12-29T14:49:37Z

```

== python3 pipeline/pick_clip.py --out out/clip.json
reel: picked italian-macarons-asmr (random): a plate of macarons, pistachio and chocolate, eaten one by one at an ASMR mic, Chiara ASMR, CC BY 3.0
reel: credit line: Footage:  Chiara ASMR, CC BY 3.0
CLIP_ID=italian-macarons-asmr

== python3 pipeline/check_clip.py --clip-json out/clip.json
reel: checking 6 frames of italian-macarons-asmr for burned-in text
reel: italian-macarons-asmr is clean: no burned-in text in 6 frames
TEXT_CLEAN=italian-macarons-asmr

== python3 pipeline/read_frames.py --clip-json out/clip.json --out out/frames --count 8
reel: 8 frames from italian-macarons-asmr.mp4 at 0.0s for 36.0s
out/frames/01.jpg
out/frames/02.jpg
out/frames/03.jpg
out/frames/04.jpg
out/frames/05.jpg
out/frames/06.jpg
out/frames/07.jpg
out/frames/08.jpg

== python3 pipeline/write_script.py --clip-json out/clip.json --frames out/frames --out out/script.json
reel: asking gemini-3.5-flash-lite for the seven lines from 8 frames
reel: the script got 503 from Gemini, trying once more
reel: the script hit the free-tier limit, waiting 25s before one more try
reel: the script failed 503: {
  "error": {
    "code": 503,
    "message": "This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.",
    "status": "UNAVAILABLE"
  }
}


== python3 pipeline/summary.py
## Reaction reel

```
nothing was encoded
```

**Clip:** italian-macarons-asmr, Chiara ASMR, CC BY 3.0, https://commons.wikimedia.org/wiki/File:ASMR_Mangio_Macarons_e_Matcha_latte.webm

**Credit on the frame:** Footage:  Chiara ASMR, CC BY 3.0
```
