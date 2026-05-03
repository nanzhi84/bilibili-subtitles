---
name: network-capture
description: Capture browser-visible data by replaying public APIs or Network-copied requests, with built-in workflows for Bilibili subtitles and X posts. Use when Codex needs to extract Bilibili subtitles, diagnose missing Bilibili subtitles, replay a Network-captured request, capture one X post, or capture a small batch of X posts from URLs/IDs using a local browser-copied GraphQL cURL file without storing credentials in git.
---

# Network Capture

## Overview

Use the bundled scripts to capture data that is already visible to the user's browser session. Current providers cover Bilibili video subtitles and X posts.

Do not store Bilibili or X login cookies in tracked files. Use `.local/` files or temporary environment variables only.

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
   - Default page is page 1. Use `--all-pages` for multi-part videos.
   - Use `--language ai-zh` or another language code to restrict output.

## Commands

List available subtitles:

```bash
python scripts/bilibili_subtitles.py "https://www.bilibili.com/video/BV1KdoGBXENw/" --cookie-file .local/bilibili-cookie.txt --list
```

Download all subtitles from page 1:

```bash
python scripts/bilibili_subtitles.py "https://www.bilibili.com/video/BV1KdoGBXENw/" --cookie-file .local/bilibili-cookie.txt --output-dir outputs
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

## Resources

- `scripts/bilibili_subtitles.py`: resolver, subtitle metadata fetcher, downloader, and exporter.
- `scripts/x_post_capture.py`: X GraphQL cURL replay, single-post capture, and small-batch capture.
- `references/cookie-auth.md`: safe ways to obtain and pass local browser credentials.
