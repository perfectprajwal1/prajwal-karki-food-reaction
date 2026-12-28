# The reaction reel pipeline

One clip in, one 1080x1920 reel out. Every step is a script under `pipeline/`, and the workflow
runs them in order so a failure stops at the step that owns it.

| Step | Script | What it does | Needs |
| --- | --- | --- | --- |
| 1 | `pick_clip.py` | one clip at random from `clips/manifest.json` | nothing |
| 2 | `check_clip.py` | refuses a clip with burned-in text | Gemini |
| 3 | `read_frames.py` | eight stills out of the chosen cut | ffmpeg |
| 4 | `write_script.py` | the seven lines, checked against `docs/script-rules.md` | Gemini |
| 5 | `make_voice.py` | Sadachbia, one request for the whole script, split back into lines on its pauses | Gemini |
| 6 | `scripts/kaggle_push_bearer.py` | pushes the lip-sync kernel, waits, collects the band | Kaggle |
| 7 | `build_plate.py` | the clip full frame, captions and credit burned in | ffmpeg |
| 8 | `composite.py` | keys the band and lays the face in bottom right | mediapipe |

## The geometry, and why these numbers

The plate is 1080x1920 and the clip fills it: a 9:16 crop of the source, taken from the full
height minus whatever strip the manifest asks to drop (`drop_bottom_px`, for a source that burns
its own watermark into the bottom of the frame). The credit sits at the top centre, 46 px, because
rule 7 puts it there and never in the captions. The captions run bottom left, 58 px, inside a
column that stops 524 px from the right edge so they can never run under the face.

The face is the 1080x960 band from Kaggle, keyed per frame with MediaPipe's selfie segmenter,
smoothed over time so the matte does not crawl, feathered 1.4 px, and faded out over its last
70 px so the cutout ends inside the food instead of on a straight line across his chest. It is
scaled to 360 px wide and sits at x 684, y 1380: bottom right, clear of the captions and above
the TikTok UI, the same placement as the reel pk approved on 28 December.

## What the steps refuse

- A clip whose file is missing, or a manifest with no usable clip, stops at step 1.
- Burned-in text of any kind, its own captions, a subscribe card, a channel watermark, stops step
  2. Those words would sit on the reel under the Nepali captions, and on the Khabar Minute
  channel that is not a small mistake. The manifest records the verdict per clip as well, so a
  clip only enters the pool after it was checked by eye once.
- Fewer than four frames stops step 2: the writer cannot see the clip.
- A script that breaks a rule gets one repair attempt, then the run fails with the faults named.
- The word budget is hard: at most 7 words in a line and 50 in all, because Sadachbia speaks about
  1.5 words a second and the reel is about 33 seconds. A script over it is rewritten once, then
  trimmed to fit, and every line's word count is printed so the drift is visible.
- A quota answer from Gemini ends the run with exit 3 and a line saying it stopped at the limit.
- A band whose length is more than 0.35 s off the voice track stops the composite: a drifting
  mouth is worse than no reel.
- The voice is one request, not seven, because the free tier counts requests and seven of them
  burned a whole day's cap on the first line. The track is split on the pauses between lines and
  the caption timings come from that split. If the split does not find exactly seven segments it
  stops the run with the count it got and the pauses it tried: guessing which segment is which
  line would put the wrong caption on the picture.
