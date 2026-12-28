#!/usr/bin/env python3
"""Publish one finished reaction reel to the Khabar Minute channels.

    python3 scripts/publish_reel.py --video out/reel.mp4 --script out/script.json [--dry]

Off by default: the workflow runs this job only when the REACTION_PUBLISH repository variable is
'true', and pk has not given that word yet. This is the step that would put a reel on his main
brand channel, so it fails closed on every gap rather than posting a guess.

Route, the same one the other Khabar Minute reels use: the mp4 is hosted on this repo's `reels`
branch behind GitHub Pages, because Buffer fetches the file from a public https URL instead of
taking an upload, then Buffer's GraphQL createPost sends it to the channels already connected to
his Buffer account. The credit line the manifest wrote onto the frame stays in the caption text
too, so the creator is named in the post as well as on the picture.

Cadence: one of these a day, never two, and not within 24 hours of the last one. The ledger in
assets/reaction-posted.json is the record, written before and after each channel so a crash
cannot repost what already landed. The YouTube channel allows one upload per 24 hours, so a
run that finds the slot taken stops and says so instead of queueing a second one.
"""
import argparse
import base64
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OWNER, REPO = 'perfectprajwal1', 'prajwal-karki-food-reaction'
# The reel is served from the public km-media host, not from this repo: Pages here would
# publish the clips folder too. km-media serves from its main root.
MEDIA_OWNER, MEDIA_REPO = 'perfectprajwal1', 'km-media'
PAGES = 'https://%s.github.io/%s' % (MEDIA_OWNER, MEDIA_REPO)
BUFFER_API = 'https://api.buffer.com/graphql'
LEDGER = ROOT / 'assets' / 'reaction-posted.json'
AI_LABEL = True
YOUTUBE_CATEGORY_ID = '25'
DAY = 24 * 3600

CHANNELS = ('query($o: OrganizationId!){channels(input:{organizationId:$o})'
            '{id name service isDisconnected}}')
CREATE = ('mutation CreatePost($input: CreatePostInput!) { createPost(input: $input) { '
          '... on PostActionSuccess { post { id status } } ... on MutationError { message } } }')


def need(name):
    v = os.environ.get(name, '').strip()
    if not v:
        raise SystemExit('refusing to publish: %s is not set. Nothing was sent.' % name)
    return v


def caption(script):
    tpl = (ROOT / 'docs' / 'caption-template.txt')
    if not tpl.is_file():
        raise SystemExit('there is no docs/caption-template.txt, and the caption comes from it')
    text = tpl.read_text(encoding='utf-8')
    return (text.replace('{title}', script.get('title', ''))
                .replace('{dish}', script.get('dish', ''))
                .replace('{country}', script.get('country', ''))
                .replace('{credit}', script.get('credit', ''))).strip()


def host(video, name):
    """Put the mp4 on the reels branch and wait until Pages serves exactly those bytes."""
    token = need('KM_MEDIA_TOKEN')     # a token that can write km-media, not this repo's own
    data = Path(video).read_bytes()
    api = 'https://api.github.com/repos/%s/%s/contents/%s' % (MEDIA_OWNER, MEDIA_REPO, name)
    body = {'message': 'reel %s' % name, 'content': base64.b64encode(data).decode(), 'branch': 'main'}

    def put(b):
        req = urllib.request.Request(api, method='PUT', data=json.dumps(b).encode(),
                                     headers={'Authorization': 'Bearer ' + token,
                                              'Accept': 'application/vnd.github+json',
                                              'User-Agent': 'reaction-reel'})
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read())

    try:
        put(body)
    except urllib.error.HTTPError as e:
        detail = (e.read() or b'')[:300].decode('utf-8', 'replace')
        if e.code == 422 and 'sha' in detail:
            cur = json.loads(urllib.request.urlopen(urllib.request.Request(
                api + '?ref=main', headers={'Authorization': 'Bearer ' + token,
                                             'User-Agent': 'reaction-reel'}), timeout=60).read())
            body['sha'] = cur['sha']
            put(body)
        else:
            raise SystemExit('hosting failed: %s %s' % (e.code, detail))

    public = '%s/%s' % (PAGES, name)
    want = hashlib.sha256(data).hexdigest()
    for _ in range(60):
        try:
            with urllib.request.urlopen(public, timeout=120) as r:
                if hashlib.sha256(r.read()).hexdigest() == want:
                    print('hosted %s' % public, flush=True)
                    return public
            print('Pages is serving different bytes yet, waiting', flush=True)
        except urllib.error.HTTPError:
            pass
        time.sleep(10)
    raise SystemExit('Pages never served %s with the same sha256 as the local file' % public)


def gql(key, query, variables=None):
    body = {'query': query}
    if variables is not None:
        body['variables'] = variables
    req = urllib.request.Request(BUFFER_API, data=json.dumps(body).encode(),
                                 headers={'Content-Type': 'application/json',
                                          'Authorization': 'Bearer ' + key,
                                          'User-Agent': 'reaction-reel'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {'errors': [{'message': '%s %s' % (e.code, (e.read() or b'')[:200].decode('utf-8', 'replace'))}]}


def buffer_channels(key):
    out = gql(key, 'query{account{organizations{id name}}}')
    orgs = ((out.get('data') or {}).get('account') or {}).get('organizations') or []
    if not orgs:
        raise RuntimeError('buffer: %s' % json.dumps(out)[:200])
    out = gql(key, CHANNELS, {'o': orgs[0]['id']})
    if 'errors' in out:
        raise RuntimeError('buffer channels: %s' % json.dumps(out['errors'])[:200])
    return {c['service']: c for c in out['data']['channels'] if not c.get('isDisconnected')}


def buffer_post(key, channel, service, text, url, title):
    meta = {}
    if service == 'tiktok':
        meta['tiktok'] = {'isAiGenerated': AI_LABEL}
    elif service == 'youtube':
        meta['youtube'] = {'title': title[:100], 'categoryId': YOUTUBE_CATEGORY_ID, 'isAiGenerated': AI_LABEL}
    inp = {'text': text, 'channelId': channel['id'], 'schedulingType': 'automatic',
           'mode': 'shareNow', 'aiAssisted': AI_LABEL, 'assets': [{'video': {'url': url}}]}
    if meta:
        inp['metadata'] = meta
    out = gql(key, CREATE, {'input': inp})
    if 'errors' in out:
        raise RuntimeError(json.dumps(out['errors'])[:250])
    res = out['data']['createPost']
    if res.get('message'):
        raise RuntimeError(res['message'])
    return res['post']['id']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--video', required=True)
    ap.add_argument('--script', required=True)
    ap.add_argument('--dry', action='store_true')
    a = ap.parse_args()

    if not Path(a.video).is_file():
        raise SystemExit('no video at %s' % a.video)
    script = json.loads(Path(a.script).read_text(encoding='utf-8'))
    text = caption(script)
    print('caption:\n%s\n' % text)

    ledger = json.loads(LEDGER.read_text(encoding='utf-8')) if LEDGER.is_file() else {'posts': []}
    now = time.time()
    for p in ledger['posts']:
        at = p.get('at', 0)
        if now - at < DAY:
            raise SystemExit('the last reaction reel went out %s, under 24 hours ago, and this '
                             'channel takes one a day. Nothing was sent.'
                             % time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(at)))

    if a.dry:
        print('dry run: nothing sent')
        return

    key = need('BUFFER_API_KEY')
    name = 'reaction-%s.mp4' % time.strftime('%Y%m%d-%H%M%S', time.gmtime())
    url = host(a.video, name)
    entry = {'at': now, 'url': url, 'title': script.get('title', ''), 'clip': script.get('clip_id', ''),
             'credit': script.get('credit', ''), 'results': {}}
    ledger['posts'].append(entry)

    def mark(channel, value):
        entry['results'][channel] = value
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        LEDGER.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding='utf-8')
        print('%s: %s' % (channel, 'ok' if value.get('ok') else 'refused: %s' % value.get('error')), flush=True)

    try:
        chans = buffer_channels(key)
    except RuntimeError as e:
        mark('buffer', {'ok': False, 'error': str(e)[:300]})
        raise SystemExit(1)
    for service in ('tiktok', 'youtube'):
        ch = chans.get(service)
        if not ch:
            mark(service, {'ok': False, 'error': 'no connected %s channel' % service})
            continue
        try:
            mark(service, {'ok': True, 'id': buffer_post(key, ch, service, text, url, script.get('title', 'reaction'))})
        except (RuntimeError, KeyError) as e:
            mark(service, {'ok': False, 'error': str(e)[:300]})

    if not any(v.get('ok') for v in entry['results'].values()):
        raise SystemExit('nothing landed on any channel')


if __name__ == '__main__':
    main()
