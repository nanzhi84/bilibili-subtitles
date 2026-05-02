# bilibili-subtitles

Codex Skill for fetching subtitles from Bilibili video pages. It resolves a BV id, queries the Bilibili web player subtitle metadata, downloads subtitle JSON, and exports subtitles as `json`, `srt`, `vtt`, or `txt`.

This Skill is useful when a video shows subtitles in the Bilibili player but the subtitle file needs to be saved locally for search, editing, translation, or archival work.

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

## Direct Script Usage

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

## Files

- `SKILL.md`: Codex Skill instructions.
- `scripts/bilibili_subtitles.py`: subtitle resolver, downloader, and exporter.
- `references/cookie-auth.md`: cookie handling guide.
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
