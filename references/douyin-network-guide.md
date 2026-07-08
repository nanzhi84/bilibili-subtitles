# Douyin Network Request Guide

Use this guide when the user needs to copy a Douyin browser request and does not know which row to choose.

## Fast Path

1. Open the Douyin video in Chrome and confirm it plays.
2. Open DevTools with Command+Option+I on macOS.
3. Go to Network.
4. Click Fetch/XHR.
5. Click the clear button, reload the page, and play the video for a few seconds.
6. Paste the numeric video id into the Network filter box if you know it. If not, search `post`, then `aweme`, then `detail`.
7. Copy the best matching row as cURL.

## Which Row To Copy

Choose the first 200 `xhr` row that matches this priority list:

1. `post/?device_platform=webapp...`
   - Best when the browser URL is a profile or user page with `modal_id=...`.
   - The request URL should contain `locate_item_id=<video_id>`.
   - It is often tens of KB or larger.

2. `aweme/detail/?...aweme_id=<video_id>`
   - Best on direct video pages.
   - Usually returns one `aweme_detail`.

3. `multi/aweme/detail/?...aweme_ids=...`
   - Good fallback for batch/detail pages.

Avoid these unless there is no better row:

- `get`
- `get_v2`
- `record`
- `suggest_words`
- `related`
- document rows such as `/video/...` or `/user/...`

## How To Copy

Right-click the row and choose:

```text
Copy > Copy as cURL
```

If Chrome offers variants, choose:

```text
Copy as cURL (bash)
```

Save it locally:

```bash
mkdir -p .local
pbpaste > .local/douyin-aweme-detail.curl
```

Check whether it is the right kind of request:

```bash
python scripts/douyin_video_capture.py --inspect-curl --curl-file .local/douyin-aweme-detail.curl
```

If the output says `"ok": true`, capture metadata:

```bash
python scripts/douyin_video_capture.py "<share-url-or-video-id>" --curl-file .local/douyin-aweme-detail.curl
```

Download the mp4 too:

```bash
python scripts/douyin_video_capture.py "<share-url-or-video-id>" --curl-file .local/douyin-aweme-detail.curl --download-media
```

Outputs go under:

```text
download/douyin/<aweme-id>/
```

## Screenshot Triage

When looking at a user's screenshot, name the exact row:

- If you see a large 200 `xhr` row named `post/?device_platform=...`, tell the user to copy that row.
- If the page URL contains `modal_id=<video_id>`, prefer a `post/?...locate_item_id=<video_id>` row.
- If you see `aweme/detail` or `multi/aweme/detail`, tell the user to copy that row.
- If the visible rows are only `get`, `get_v2`, `record`, `suggest_words`, or `related`, ask them to clear Network, reload, and search `post` or the video id.

Never ask the user to understand `aweme_id`, signatures, or cookie internals. Give the concrete row name and the copy action.
