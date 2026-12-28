# Prajwal Karki Food Reaction

Food reaction channel: street food and dishes from around the world, reacted to and cut into
short vertical reels.

| File | What it is |
|---|---|
| `build_reel.py` | builds a reel from footage, captions and voice |
| `script-spec.md` | how a script is written |
| `sources.md` | footage shortlist, with the licence checked per file |
| `used.md` | which dish and source each reel already used, so nothing repeats |
| `scripts/` | per-reel scripts |
| `clips/` | source clips pulled in from TikTok or Instagram |
| `scripts/download_clip.py` | the downloader described below |

## Pulling in a reaction clip (TikTok or Instagram)

Two ways to use it: a button in the browser on your phone, or the command line.

### From the phone, no install

1. Open the repo on github.com or in the GitHub app.
2. **Actions** tab, left column: **Download clip**.
3. **Run workflow** (right side), paste the link to **one** TikTok video or Instagram reel, and
   leave the folder box empty or type a name like `batch1`.
4. Run it. The run takes about a minute.
5. The clip is saved into `clips/` and committed to the repo. The run page shows the saved file
   name, its length and its resolution, and the same clip is attached to the run as a download
   (kept 90 days).

### From a computer

```bash
pip install -r requirements.txt
sudo apt install ffmpeg        # once; needed to join the best video and audio
python scripts/download_clip.py "https://www.tiktok.com/@someone/video/1234567890"
python scripts/download_clip.py "<link>" --json        # machine-readable result
python scripts/download_clip.py "<link>" --out clips/batch1
```

It prints the saved file, its duration, its resolution and its size. `--json` prints the same as
one JSON object, which is what the next step (cutting the reel) can read.

### What comes out

`clips/tiktok-khabarminute-2026-11-16-7708508793197432070.mp4`

`<platform>-<creator>-<upload date>-<post id>`, so the file says who made it and when it went up.
Next to it sits a `.json` with the source link, the creator, the title, the date and a credit
line. That sidecar is the record of where the clip came from; keep it with the clip.

Quality: best video and audio the site offers, merged to mp4. No watermark is removed or added,
and nothing hides who made the clip.

## Limits, honestly

- **The sites block server downloads a lot.** TikTok and Instagram both treat a GitHub runner
  like a robot, and it is one. Expect some links to fail with a 403, a bot check or "login
  required", and expect that to change from week to week. In testing on 2026-12-28 one public
  TikTok reel and one public Instagram reel both downloaded from the runner, so the route does
  work; posts that are private, follower-only or age-restricted will not, because this
  downloader signs in to nothing. When a link fails, retry later, or download the clip on your
  phone and upload it to `clips/` by hand.
- **ffmpeg is needed for the best quality, and for Instagram at all.** Instagram serves video
  and audio as two streams that have to be joined, so without ffmpeg those links fail. The
  workflow installs ffmpeg; on your own computer install it too, or the script falls back to
  whatever single ready-made file the site offers (usually lower quality, and nothing at all on
  Instagram).
- **Quality is whatever the site serves a server.** It asks for the best video and audio
  available and merges them, but TikTok often hands a server only its 480p copy while the app
  plays a sharper one. The run page and the sidecar file state the resolution you actually got,
  so check it before building a reel from the clip.
- **yt-dlp goes stale.** The sites change their pages often, so the pinned version in
  `requirements.txt` will eventually stop working. When failures say "unable to extract", bump
  the pin to the current release and run again.
- **The clip belongs to the person who made it.** Downloading it is not permission to post it.
  Use it with the creator's permission, or with clear credit to them in the caption, and never
  re-upload someone else's video as if it were yours: that is what gets an account struck or
  banned. The run page and the sidecar file both carry the credit line for exactly this reason.
- **Repo size.** A clip is capped at 95 MB because GitHub rejects files over 100 MB and warns
  over 50 MB. Every clip lives in the repo's history for good, so keep `clips/` to the clips
  actually used in a reel, and delete the rest when the reel is built.
- **One link at a time.** A playlist or a whole profile is refused on purpose.
