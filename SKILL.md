---
name: network-capture
description: Capture browser-visible data by replaying public APIs or Network-copied requests, with built-in workflows for Bilibili subtitles, X posts, and Douyin video metadata/script candidates. Use when Codex needs to extract Bilibili subtitles, diagnose missing Bilibili subtitles, replay a Network-captured request, capture one X post, capture Douyin video metadata from short-share URLs/IDs, or capture small batches using local browser-copied cURL files without storing credentials in git.
---

# Network Capture

## Overview

Use the bundled scripts to capture data that is already visible to the user's browser session. Current providers cover Bilibili video subtitles, X posts, and Douyin video metadata/script candidates.

Do not store Bilibili, X, or Douyin login cookies in tracked files. Use `.local/` files or temporary environment variables only.

## Mandatory User Guidance

When a user asks for a Network-copied request and has not already provided one, do not only say "copy a cURL request". Give a concrete target row and a copy checklist.

For Douyin, always guide the user like this before asking for credentials or cURL:

1. Tell them to open DevTools > Network > Fetch/XHR, clear the list, reload or reopen the video, and play it for a few seconds.
2. If a numeric video id is known, tell them to paste it into the Network filter box. If not, tell them to search `post`, then `aweme`, then `detail`.
3. Tell them to copy the first matching 200 `xhr` row in this priority order:
   - Best on profile/modal pages: `post/?...` with `locate_item_id=<video_id>`, usually tens of KB or larger.
   - Best on direct video pages: `aweme/detail/?...aweme_id=<video_id>`.
   - Good batch/detail fallback: `multi/aweme/detail/?...aweme_ids=...`.
   - Avoid tiny rows like `get`, `get_v2`, `record`, `suggest_words`, and `related` unless no better row exists.
4. Tell them to right-click that row and choose Copy > Copy as cURL, preferably Copy as cURL (bash).
5. If the user sends a screenshot, inspect the visible rows and name the exact row to copy. For example: "copy the large 200 xhr `post/?device_platform=...` row."
6. If the user attaches pasted cURL, save it under `.local/`, run `python scripts/douyin_video_capture.py --inspect-curl --curl-file <file>`, then proceed only if the inspection says `ok: true`.

Use `references/douyin-network-guide.md` for the user-facing Douyin copy walkthrough.

## Bilibili Workflow

1. Resolve the video:
   - Accept a full Bilibili video URL or a BV id.
   - Let the script fetch `aid`, `cid`, title, and page metadata from `x/web-interface/view`.

2. Fetch subtitle metadata:
   - Use `x/player/wbi/v2` with `aid`/`bvid` and `cid`.
   - If `need_login_subtitle` is true or no subtitles are returned for a video that shows subtitles in the browser, request a logged-in Cookie from the user.

3. Handle authentication:
   - Prefer `BILIBILI_COOKIE` for one-off local use.
   - Prefer `--cookie-file` with a file under `.local/` when repeating runs in a workspace.
   - Never commit cookie files, copied cURL commands, `.env` files, or subtitle outputs.
   - If the user only has browser access, read `references/cookie-auth.md`.

4. Export subtitles:
   - Default formats are `json`, `srt`, `vtt`, and `txt`.
   - Default output root is `download/bilibili/`.
   - Default page is page 1. Use `--all-pages` for multi-part videos.
   - Use `--language ai-zh` or another language code to restrict output.

## Commands

List available subtitles:

```bash
python scripts/bilibili_subtitles.py "https://www.bilibili.com/video/BV1KdoGBXENw/" --cookie-file .local/bilibili-cookie.txt --list
```

Download all subtitles from page 1:

```bash
python scripts/bilibili_subtitles.py "https://www.bilibili.com/video/BV1KdoGBXENw/" --cookie-file .local/bilibili-cookie.txt
```

Download only Chinese SRT and TXT:

```bash
python scripts/bilibili_subtitles.py BV1KdoGBXENw --cookie-file .local/bilibili-cookie.txt --language ai-zh --format srt --format txt
```

Use an environment variable instead of a cookie file:

```bash
BILIBILI_COOKIE='SESSDATA=...; DedeUserID=...' python scripts/bilibili_subtitles.py BV1KdoGBXENw
```

## Failure Handling

- If the script reports `need_login_subtitle`, the current anonymous request cannot see the subtitle list. Ask the user for a logged-in Cookie or a Network request copied as cURL.
- If a logged-in request still returns no subtitles, report that the account cannot see subtitles or the video has none.
- If a subtitle URL fails, rerun metadata fetching instead of reusing an old `auth_key`; subtitle URLs are temporary.
- If Bilibili changes the API shape, compare with current browser Network traffic and update only the script, keeping the Skill instructions stable.

## X Workflow

1. Ask the user for an X post URL and a browser-copied GraphQL cURL request when logged-in access is needed.
   - Prefer `TweetResultByRestId` for single-post and small-batch capture.
   - Use `TweetDetail` only when conversation context or replies are needed.
   - Ignore `user_flow`; it is usually login or onboarding traffic.

2. Save the cURL in an ignored local file:

```text
.local/x-request.curl
```

3. Capture one post:

```bash
python scripts/x_post_capture.py "https://x.com/Morris_LT/status/2050730654829346866" --curl-file .local/x-request.curl
```

4. Capture a small batch:

```bash
python scripts/x_post_capture.py --input-file .local/x-targets.txt --curl-file .local/x-request.curl --sleep 1.5
```

Use one URL or numeric post id per line in `.local/x-targets.txt`. For batches around 50-100 posts, keep a nonzero delay and expect occasional failures when X expires session or request metadata.

5. Review outputs:
   - Default root: `download/x/`.
   - `raw.json`: original GraphQL response.
   - `post.json`: normalized post fields.
   - `post.md`: readable post export.
   - `media.json`: media URL list.
   - `summary.json`: batch status.

## X Failure Handling

- If the response is not JSON, the copied request may be the page navigation request instead of GraphQL.
- If X returns authentication or CSRF errors, refresh the page and copy a new `TweetResultByRestId` cURL.
- If some posts fail in a batch, inspect `summary.json`; rerun only failed IDs after refreshing `.local/x-request.curl`.
- Do not invent missing business logic for protected, deleted, age-gated, or region-limited posts; report that the current account cannot read them.

## Douyin Workflow

Use this workflow for scripts, competitor-video research, and metadata that the user's logged-in browser can already view. Douyin's web APIs often include short-lived or signed query parameters, so prefer replaying a Network-copied Fetch/XHR cURL request instead of relying on a raw Cookie alone.

1. Resolve the video:
   - Accept a full Douyin video URL, a `v.douyin.com` short-share URL, pasted share text, or a numeric `aweme_id`.
   - Use `--resolve-only` to turn short-share text into `aweme_id` values before capture.

2. Copy a detail request:
   - Open the target video in the logged-in browser.
   - Open DevTools > Network > Fetch/XHR.
   - Prefer the concrete row guidance in `Mandatory User Guidance` above.
   - Look for a JSON request whose path contains `/aweme/v1/web/aweme/detail/`, `/aweme/v1/web/multi/aweme/detail/`, `/aweme/v1/web/aweme/post/`, or another request returning `aweme_detail` / `aweme_list`.
   - Copy that request as cURL and save it in `.local/douyin-aweme-detail.curl`.
   - If only a Cookie is available, save it in `.local/douyin-cookie.txt`, but still prefer a copied cURL because `a_bogus`, `msToken`, and related values may be request-specific.

Inspect a copied cURL without sending it:

```bash
python scripts/douyin_video_capture.py --inspect-curl --curl-file .local/douyin-aweme-detail.curl
```

3. Capture one video:

```bash
python scripts/douyin_video_capture.py "https://v.douyin.com/qJwgb69eUJE/" --curl-file .local/douyin-aweme-detail.curl --cookie-file .local/douyin-cookie.txt
```

Add `--download-media` when the video file itself should be saved:

```bash
python scripts/douyin_video_capture.py "https://v.douyin.com/qJwgb69eUJE/" --curl-file .local/douyin-aweme-detail.curl --cookie-file .local/douyin-cookie.txt --download-media
```

4. Capture a small batch:

```bash
python scripts/douyin_video_capture.py --input-file .local/douyin-targets.txt --curl-file .local/douyin-aweme-detail.curl --sleep 1.5
```

Use one share URL, full video URL, pasted share text, or numeric `aweme_id` per line in `.local/douyin-targets.txt`.

5. Review outputs:
   - Default root: `download/douyin/`.
   - `raw.json`: original API response.
   - `video.json`: normalized description, author, metrics, hashtags, music, media URLs, and text/script candidates.
   - `video.md`: readable export for review.
   - `script.txt`: compact description plus any caption/subtitle/OCR/ASR-like text fields present in the response.
   - `media.json`: media URL list.
   - `<aweme_id>_video.play_addr.mp4`: downloaded video file when `--download-media` is used.
   - `summary.json`: batch status.

## Douyin Failure Handling

- If short-link resolution succeeds but capture fails, the cURL request is probably stale, signed for another video, or copied from the document request rather than Fetch/XHR.
- If the response is HTML, copy a Fetch/XHR API request, not the page navigation request.
- If the response contains a nonzero `status_code`, refresh the browser page and copy a fresh request.
- If batch rewriting fails for some IDs, rerun those videos after opening each video in the browser and copying a fresh detail cURL. Signed params such as `a_bogus` may not survive ID rewriting.
- If `--download-media` fails but `media.json` contains video URLs, try a fresh detail cURL or pass `--download-field video.download_addr` / `--download-field video.play_addr_h264` to choose another response field.
- If `script.txt` only contains the description, the API response did not expose spoken subtitles. Do not invent a transcript; use a browser-visible caption/ASR endpoint if present, or run a separate ASR workflow on media the user is allowed to process.

## Resources

- `scripts/bilibili_subtitles.py`: resolver, subtitle metadata fetcher, downloader, and exporter.
- `scripts/x_post_capture.py`: X GraphQL cURL replay, single-post capture, and small-batch capture.
- `scripts/douyin_video_capture.py`: Douyin short-link resolver, cURL replay, metadata normalizer, and script-candidate exporter.
- `references/cookie-auth.md`: safe ways to obtain and pass local browser credentials.
- `references/douyin-network-guide.md`: user-facing guide for choosing the right Douyin Network row.
