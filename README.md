# network-capture

Codex Skill for capturing browser-visible data by replaying public APIs or Network-copied requests.

For Bilibili, it resolves a BV id, queries the web player subtitle metadata, downloads subtitle JSON, and exports subtitles as `json`, `srt`, `vtt`, or `txt`. For X, it replays a browser-copied GraphQL cURL request and writes normalized post data for one post or a small batch. For Douyin, it resolves short-share URLs and replays a browser-copied video detail API cURL to export competitor-video metadata and script/text candidates.

## Install

Clone this repository into your Codex skills directory:

```bash
git clone <repo-url> ~/.codex/skills/network-capture
```

On Windows PowerShell:

```powershell
git clone <repo-url> $env:USERPROFILE\.codex\skills\network-capture
```

Then invoke it in Codex with:

```text
Use $network-capture to fetch subtitles from https://www.bilibili.com/video/BV1KdoGBXENw/
```

Or:

```text
Use $network-capture to capture these X post URLs from .local/x-targets.txt.
```

Or:

```text
Use $network-capture to capture this Douyin share URL into a script candidate export.
```

## Bilibili Usage

List subtitles for a video:

```bash
python scripts/bilibili_subtitles.py "https://www.bilibili.com/video/BV1KdoGBXENw/" --list
```

Download all subtitle languages from page 1:

```bash
python scripts/bilibili_subtitles.py BV1KdoGBXENw
```

By default, subtitle files are written under `download/bilibili/<BV-id>/`.

Download only Chinese subtitles as SRT and TXT:

```bash
python scripts/bilibili_subtitles.py BV1KdoGBXENw --language ai-zh --format srt --format txt
```

For multi-part videos:

```bash
python scripts/bilibili_subtitles.py BVxxxxxxxxxx --all-pages
```

## Logged-In Subtitles

Some Bilibili videos return `need_login_subtitle`, which means anonymous requests cannot see the subtitle list. Use a temporary cookie from your own logged-in browser session.

Preferred local setup:

```text
.local/bilibili-cookie.txt
```

The file can contain:

```text
Cookie: SESSDATA=...; DedeUserID=...; DedeUserID__ckMd5=...
```

Then run:

```bash
python scripts/bilibili_subtitles.py BV1KdoGBXENw --cookie-file .local/bilibili-cookie.txt
```

`.local/` is ignored by git. Do not commit `SESSDATA`, copied cURL commands, `.env` files, or downloaded subtitle outputs.

## Getting a Cookie

1. Log in to Bilibili in Chrome or Edge.
2. Open the target video and confirm subtitles are visible.
3. Open DevTools.
4. Use either Application > Storage > Cookies, or Network > `x/player/wbi/v2`.
5. Copy the `Cookie:` request header or at least `SESSDATA` and `DedeUserID`.
6. Save it to `.local/bilibili-cookie.txt`.

More detail is in `references/cookie-auth.md`.

## X Post Capture

X's official API uses `api.x.com/2/tweets/:id` with developer credentials. This Skill instead supports the browser Network workflow: copy a logged-in `TweetResultByRestId` GraphQL request as cURL, save it locally, and replay it for post URLs or ids that the same account can already view.

Save the copied cURL request here:

```text
.local/x-request.curl
```

The best template request usually looks like:

```text
https://x.com/i/api/graphql/<query-id>/TweetResultByRestId?variables=...
```

Capture one post:

```bash
python scripts/x_post_capture.py "https://x.com/Morris_LT/status/2050730654829346866" --curl-file .local/x-request.curl
```

Capture a small batch:

```bash
python scripts/x_post_capture.py --input-file .local/x-targets.txt --curl-file .local/x-request.curl --sleep 1.5
```

`.local/x-targets.txt` should contain one post URL or numeric post id per line:

```text
https://x.com/Morris_LT/status/2050730654829346866
2050730654829346866
```

The script de-duplicates ids, rewrites the `variables.tweetId` value in the copied request, updates the `referer`, and writes each post under `download/x/<post-id>/`.

Outputs:

- `raw.json`: original GraphQL response.
- `post.json`: normalized post, author, metrics, links, and media.
- `post.md`: readable export.
- `media.json`: media URL list.
- `summary.json`: batch status.

For 50-100 posts, keep a nonzero `--sleep` value. If the request expires or X returns authentication errors, refresh the target page and replace `.local/x-request.curl` with a new copied request.

Do not commit `.local/x-request.curl`. It contains login tokens such as `auth_token` and `ct0`.

## Douyin Video Capture

Douyin's web detail APIs often depend on short-lived or signed browser request parameters. The robust workflow is to copy a JSON Fetch/XHR request from the browser Network panel, save it locally, and let the script resolve/replay it only for videos that the same account can already view.

When guiding a user, do not ask them to guess hidden API names. Tell them to copy the best visible 200 `xhr` row in this order:

1. `post/?device_platform=webapp...` with `locate_item_id=<video-id>` on profile/modal pages.
2. `aweme/detail/?...aweme_id=<video-id>` on direct video pages.
3. `multi/aweme/detail/?...aweme_ids=...` as a fallback.

Avoid tiny `get`, `get_v2`, `record`, `suggest_words`, and `related` rows. More detail is in `references/douyin-network-guide.md`.

Resolve a short-share URL or pasted share text to `aweme_id` first:

```bash
python scripts/douyin_video_capture.py --resolve-only "https://v.douyin.com/qJwgb69eUJE/"
```

Save a copied Douyin detail cURL request here:

```text
.local/douyin-aweme-detail.curl
```

Validate the copied cURL without sending it:

```bash
python scripts/douyin_video_capture.py --inspect-curl --curl-file .local/douyin-aweme-detail.curl
```

Good template requests usually contain one of these paths and return JSON with `aweme_detail`, `aweme_details`, or `aweme_list`:

```text
https://www.douyin.com/aweme/v1/web/aweme/detail/?aweme_id=...
https://www.douyin.com/aweme/v1/web/multi/aweme/detail/?aweme_ids=...
```

Profile/modal pages may also expose the current video through:

```text
https://www.douyin.com/aweme/v1/web/aweme/post/?...&locate_item_id=...
```

Capture one video:

```bash
python scripts/douyin_video_capture.py "https://v.douyin.com/qJwgb69eUJE/" --curl-file .local/douyin-aweme-detail.curl
```

Download the video file as well:

```bash
python scripts/douyin_video_capture.py "https://v.douyin.com/qJwgb69eUJE/" --curl-file .local/douyin-aweme-detail.curl --download-media
```

If you keep cookies separately, save them under `.local/` and pass the file:

```bash
python scripts/douyin_video_capture.py 7658800538812714276 --curl-file .local/douyin-aweme-detail.curl --cookie-file .local/douyin-cookie.txt
```

Capture a small batch:

```bash
python scripts/douyin_video_capture.py --input-file .local/douyin-targets.txt --curl-file .local/douyin-aweme-detail.curl --sleep 1.5
```

`.local/douyin-targets.txt` should contain one target per line. A target can be a full video URL, a `v.douyin.com` short-share URL, pasted share text, or a numeric `aweme_id`.

Outputs are written under `download/douyin/<aweme-id>/`:

- `raw.json`: original API response.
- `video.json`: normalized description, author, metrics, hashtags, music, media URLs, and text/script candidates.
- `video.md`: readable export.
- `script.txt`: compact description plus any caption/subtitle/OCR/ASR-like fields present in the response.
- `media.json`: media URL list.
- `<aweme-id>_video.play_addr.mp4`: downloaded video when `--download-media` is used.
- `summary.json`: batch status.

If `script.txt` only contains the description, the captured API response did not expose spoken subtitles. Use a browser-visible caption/ASR endpoint if one exists, or run a separate ASR workflow on media you are allowed to process.

If the default media field fails to download, choose another URL field from `media.json`:

```bash
python scripts/douyin_video_capture.py 7658800538812714276 --curl-file .local/douyin-aweme-detail.curl --download-media --download-field video.download_addr
```

## Files

- `SKILL.md`: Codex Skill instructions.
- `scripts/bilibili_subtitles.py`: subtitle resolver, downloader, and exporter.
- `scripts/x_post_capture.py`: X GraphQL cURL replay and post exporter.
- `scripts/douyin_video_capture.py`: Douyin short-link resolver, API cURL replay, and script-candidate exporter.
- `references/cookie-auth.md`: credential handling guide.
- `references/douyin-network-guide.md`: plain-language guide for choosing the right Douyin Network request.
- `agents/openai.yaml`: Codex UI metadata.

## Remote Push

Create an empty remote repository first, then connect and push:

```bash
git remote add origin <remote-url>
git push -u origin main
```

Before pushing, check:

```bash
git status --short --ignored
```

Only ignored local files such as `.local/`, `download/`, and legacy `outputs/` should remain outside commits.
