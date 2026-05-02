---
name: bilibili-subtitles
description: Fetch Bilibili video subtitles from public or logged-in web player APIs and export them as JSON, SRT, VTT, or TXT. Use when Codex needs to extract subtitles for a Bilibili BV/video URL, diagnose missing Bilibili subtitles, reproduce a Network-captured subtitle request, or guide a user through providing a temporary Bilibili Cookie without storing credentials in git.
---

# Bilibili Subtitles

## Overview

Use the bundled script to resolve a Bilibili video URL or BV id, query the web player subtitle metadata, download subtitle JSON, and export usable subtitle files.

Do not store Bilibili login cookies in this skill repository. Use a temporary environment variable or an ignored local file when a video requires login.

## Workflow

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

## Resources

- `scripts/bilibili_subtitles.py`: resolver, subtitle metadata fetcher, downloader, and exporter.
- `references/cookie-auth.md`: safe ways to obtain and pass a Bilibili Cookie.
