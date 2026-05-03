# bilibili-subtitles

Codex Skill for fetching subtitles from Bilibili video pages and capturing X posts that are visible in a logged-in browser session.

For Bilibili, it resolves a BV id, queries the web player subtitle metadata, downloads subtitle JSON, and exports subtitles as `json`, `srt`, `vtt`, or `txt`. For X, it replays a browser-copied GraphQL cURL request and writes normalized post data for one post or a small batch.

## Install

Clone this repository into your Codex skills directory:

```bash
git clone <repo-url> ~/.codex/skills/bilibili-subtitles
```

On Windows PowerShell:

```powershell
git clone <repo-url> $env:USERPROFILE\.codex\skills\bilibili-subtitles
```

Then invoke it in Codex with:

```text
Use $bilibili-subtitles to fetch subtitles from https://www.bilibili.com/video/BV1KdoGBXENw/
```

Or:

```text
Use $bilibili-subtitles to capture these X post URLs from .local/x-targets.txt.
```

## Bilibili Usage

List subtitles for a video:

```bash
python scripts/bilibili_subtitles.py "https://www.bilibili.com/video/BV1KdoGBXENw/" --list
```

Download all subtitle languages from page 1:

```bash
python scripts/bilibili_subtitles.py BV1KdoGBXENw --output-dir outputs
```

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

The script de-duplicates ids, rewrites the `variables.tweetId` value in the copied request, updates the `referer`, and writes each post under `outputs/x/<post-id>/`.

Outputs:

- `raw.json`: original GraphQL response.
- `post.json`: normalized post, author, metrics, links, and media.
- `post.md`: readable export.
- `media.json`: media URL list.
- `summary.json`: batch status.

For 50-100 posts, keep a nonzero `--sleep` value. If the request expires or X returns authentication errors, refresh the target page and replace `.local/x-request.curl` with a new copied request.

Do not commit `.local/x-request.curl`. It contains login tokens such as `auth_token` and `ct0`.

## Files

- `SKILL.md`: Codex Skill instructions.
- `scripts/bilibili_subtitles.py`: subtitle resolver, downloader, and exporter.
- `scripts/x_post_capture.py`: X GraphQL cURL replay and post exporter.
- `references/cookie-auth.md`: credential handling guide.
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

Only ignored local files such as `.local/` and `outputs/` should remain outside commits.
