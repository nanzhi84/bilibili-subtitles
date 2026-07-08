#!/usr/bin/env python3
"""Download Bilibili subtitles through the web player metadata APIs."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


VIEW_API = "https://api.bilibili.com/x/web-interface/view"
PLAYER_APIS = (
    "https://api.bilibili.com/x/player/wbi/v2",
    "https://api.bilibili.com/x/player/v2",
)
DEFAULT_FORMATS = ("json", "srt", "vtt", "txt")
DEFAULT_OUTPUT_DIR = "download/bilibili"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class BilibiliSubtitleError(RuntimeError):
    pass


def extract_bvid(value: str) -> str:
    match = re.search(r"(BV[0-9A-Za-z]+)", value)
    if not match:
        raise BilibiliSubtitleError(f"Could not find a BV id in: {value}")
    return match.group(1)


def request_json(
    url: str,
    *,
    cookie: str | None = None,
    referer: str | None = None,
    timeout: int = 20,
) -> dict[str, Any]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/plain, */*",
    }
    if referer:
        headers["Referer"] = referer
    if cookie:
        headers["Cookie"] = cookie

    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read().decode("utf-8-sig")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise BilibiliSubtitleError(f"HTTP {exc.code} for {url}: {body[:300]}") from exc
    except urllib.error.URLError as exc:
        raise BilibiliSubtitleError(f"Request failed for {url}: {exc.reason}") from exc

    try:
        return json.loads(payload)
    except json.JSONDecodeError as exc:
        raise BilibiliSubtitleError(f"Response was not JSON for {url}") from exc


def api_get(
    base_url: str,
    params: dict[str, Any],
    *,
    cookie: str | None,
    referer: str,
) -> dict[str, Any]:
    url = f"{base_url}?{urllib.parse.urlencode(params)}"
    data = request_json(url, cookie=cookie, referer=referer)
    if data.get("code") != 0:
        raise BilibiliSubtitleError(
            f"Bilibili API returned code {data.get('code')}: {data.get('message')}"
        )
    return data


def parse_cookie_text(text: str) -> str:
    text = text.strip()
    if not text:
        return ""

    header_match = re.search(r"(?i)Cookie:\s*([^'\"\r\n]+)", text)
    if header_match:
        return header_match.group(1).strip()

    one_line = " ".join(line.strip() for line in text.splitlines() if line.strip())
    if "SESSDATA=" in one_line and ";" in one_line and "\t" not in text:
        return one_line.removeprefix("Cookie:").strip()

    cookies: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("\t")]
        if len(parts) >= 7 and parts[0].startswith("."):
            name, value = parts[-2], parts[-1]
        elif len(parts) >= 2:
            name, value = parts[0], parts[1]
        else:
            continue
        if re.fullmatch(r"[A-Za-z0-9_%.-]+", name) and value:
            cookies.append(f"{name}={value}")

    return "; ".join(cookies)


def load_cookie(args: argparse.Namespace) -> str | None:
    if args.cookie:
        cookie = parse_cookie_text(args.cookie)
    elif args.cookie_file:
        path = Path(args.cookie_file)
        if not path.exists():
            raise BilibiliSubtitleError(f"Cookie file does not exist: {path}")
        cookie = parse_cookie_text(path.read_text(encoding="utf-8"))
    else:
        cookie = parse_cookie_text(os.environ.get("BILIBILI_COOKIE", ""))

    return cookie or None


def normalize_subtitle_url(url: str) -> str:
    if url.startswith("//"):
        return f"https:{url}"
    if url.startswith("http://") or url.startswith("https://"):
        return url
    raise BilibiliSubtitleError(f"Unsupported subtitle URL: {url}")


def format_timestamp(seconds: float, *, separator: str) -> str:
    milliseconds = int(round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02}{separator}{millis:03}"


def render_srt(lines: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for index, line in enumerate(lines, start=1):
        start = format_timestamp(float(line["from"]), separator=",")
        end = format_timestamp(float(line["to"]), separator=",")
        blocks.append(f"{index}\n{start} --> {end}\n{line['content']}")
    return "\n\n".join(blocks) + "\n"


def render_vtt(lines: list[dict[str, Any]]) -> str:
    blocks = ["WEBVTT", ""]
    for line in lines:
        start = format_timestamp(float(line["from"]), separator=".")
        end = format_timestamp(float(line["to"]), separator=".")
        blocks.append(f"{start} --> {end}\n{line['content']}")
    return "\n\n".join(blocks) + "\n"


def render_txt(lines: list[dict[str, Any]]) -> str:
    return "\n".join(str(line.get("content", "")) for line in lines) + "\n"


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_outputs(
    *,
    output_root: Path,
    bvid: str,
    page_index: int,
    subtitle: dict[str, Any],
    subtitle_json: dict[str, Any],
    formats: tuple[str, ...],
) -> dict[str, Any]:
    lines = subtitle_json.get("body")
    if not isinstance(lines, list):
        raise BilibiliSubtitleError("Subtitle JSON does not contain a body list")

    language = str(subtitle.get("lan") or "unknown")
    base = output_root / bvid / f"{bvid}_p{page_index}_{language}"
    files: dict[str, str] = {}

    if "json" in formats:
        path = base.with_suffix(".json")
        write_text(path, json.dumps(subtitle_json, ensure_ascii=False, indent=2) + "\n")
        files["json"] = str(path.resolve())
    if "srt" in formats:
        path = base.with_suffix(".srt")
        write_text(path, render_srt(lines))
        files["srt"] = str(path.resolve())
    if "vtt" in formats:
        path = base.with_suffix(".vtt")
        write_text(path, render_vtt(lines))
        files["vtt"] = str(path.resolve())
    if "txt" in formats:
        path = base.with_suffix(".txt")
        write_text(path, render_txt(lines))
        files["txt"] = str(path.resolve())

    return {
        "language": language,
        "label": subtitle.get("lan_doc") or "",
        "line_count": len(lines),
        "files": files,
    }


def get_video_info(bvid: str, *, cookie: str | None, referer: str) -> dict[str, Any]:
    return api_get(VIEW_API, {"bvid": bvid}, cookie=cookie, referer=referer)["data"]


def get_player_info(
    *,
    bvid: str,
    aid: int,
    cid: int,
    cookie: str | None,
    referer: str,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for api_url in PLAYER_APIS:
        try:
            return api_get(
                api_url,
                {"aid": aid, "bvid": bvid, "cid": cid},
                cookie=cookie,
                referer=referer,
            )["data"]
        except BilibiliSubtitleError as exc:
            last_error = exc
    raise BilibiliSubtitleError(f"Could not fetch player info: {last_error}")


def select_pages(video_info: dict[str, Any], args: argparse.Namespace) -> list[dict[str, Any]]:
    pages = video_info.get("pages")
    if not isinstance(pages, list) or not pages:
        raise BilibiliSubtitleError("Video metadata did not contain any pages")

    if args.all_pages:
        return pages

    page_number = args.page
    if page_number < 1 or page_number > len(pages):
        raise BilibiliSubtitleError(f"Page {page_number} is outside 1..{len(pages)}")
    return [pages[page_number - 1]]


def filter_subtitles(
    subtitles: list[dict[str, Any]],
    languages: list[str] | None,
) -> list[dict[str, Any]]:
    if not languages:
        return subtitles

    wanted = {language.lower() for language in languages}
    selected = [
        subtitle
        for subtitle in subtitles
        if str(subtitle.get("lan", "")).lower() in wanted
        or str(subtitle.get("lan_doc", "")).lower() in wanted
    ]
    if not selected:
        available = ", ".join(
            f"{item.get('lan')} ({item.get('lan_doc')})" for item in subtitles
        )
        raise BilibiliSubtitleError(
            f"No subtitles matched {', '.join(languages)}. Available: {available}"
        )
    return selected


def collect_page_subtitles(
    *,
    bvid: str,
    aid: int,
    page: dict[str, Any],
    cookie: str | None,
    referer: str,
    languages: list[str] | None,
) -> dict[str, Any]:
    cid = int(page["cid"])
    player = get_player_info(bvid=bvid, aid=aid, cid=cid, cookie=cookie, referer=referer)
    subtitle_info = player.get("subtitle") or {}
    subtitles = subtitle_info.get("subtitles") or []
    if not subtitles:
        if player.get("need_login_subtitle"):
            raise BilibiliSubtitleError(
                "This video requires login to view subtitles. "
                "Set BILIBILI_COOKIE or pass --cookie-file with a logged-in Cookie."
            )
        raise BilibiliSubtitleError(
            "No subtitles were returned. If the browser shows subtitles, provide a logged-in Cookie."
        )

    filtered = filter_subtitles(subtitles, languages)
    return {
        "page": int(page.get("page") or 1),
        "part": page.get("part") or "",
        "cid": cid,
        "subtitles": filtered,
    }


def parse_formats(values: list[str] | None) -> tuple[str, ...]:
    if not values:
        return DEFAULT_FORMATS
    formats: list[str] = []
    for value in values:
        for item in value.split(","):
            item = item.strip().lower()
            if item not in DEFAULT_FORMATS:
                raise BilibiliSubtitleError(f"Unsupported format: {item}")
            if item not in formats:
                formats.append(item)
    return tuple(formats)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download Bilibili subtitles as JSON, SRT, VTT, or TXT."
    )
    parser.add_argument("video", help="Bilibili BV id or video URL")
    parser.add_argument("--cookie", help="Raw Cookie header value. Prefer --cookie-file.")
    parser.add_argument("--cookie-file", help="File containing Cookie, cURL, or cookie table rows")
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR, help="Output root directory")
    parser.add_argument("--page", type=int, default=1, help="1-based page number")
    parser.add_argument("--all-pages", action="store_true", help="Download subtitles for all pages")
    parser.add_argument("--language", action="append", help="Language code or label, repeatable")
    parser.add_argument(
        "--format",
        dest="formats",
        action="append",
        help="Output format: json, srt, vtt, txt. Repeat or comma-separate.",
    )
    parser.add_argument("--list", action="store_true", help="List available subtitles only")
    return parser


def run(args: argparse.Namespace) -> dict[str, Any]:
    bvid = extract_bvid(args.video)
    referer = f"https://www.bilibili.com/video/{bvid}/"
    cookie = load_cookie(args)
    formats = parse_formats(args.formats)

    video_info = get_video_info(bvid, cookie=cookie, referer=referer)
    aid = int(video_info["aid"])
    pages = select_pages(video_info, args)
    page_results = [
        collect_page_subtitles(
            bvid=bvid,
            aid=aid,
            page=page,
            cookie=cookie,
            referer=referer,
            languages=args.language,
        )
        for page in pages
    ]

    result: dict[str, Any] = {
        "bvid": bvid,
        "aid": aid,
        "title": video_info.get("title") or "",
        "pages": [],
    }

    if args.list:
        for page_result in page_results:
            result["pages"].append(
                {
                    "page": page_result["page"],
                    "part": page_result["part"],
                    "cid": page_result["cid"],
                    "subtitles": [
                        {
                            "language": subtitle.get("lan"),
                            "label": subtitle.get("lan_doc"),
                            "ai_type": subtitle.get("ai_type"),
                            "ai_status": subtitle.get("ai_status"),
                        }
                        for subtitle in page_result["subtitles"]
                    ],
                }
            )
        return result

    output_root = Path(args.output_dir)
    for page_result in page_results:
        page_output: dict[str, Any] = {
            "page": page_result["page"],
            "part": page_result["part"],
            "cid": page_result["cid"],
            "outputs": [],
        }
        for subtitle in page_result["subtitles"]:
            subtitle_url = normalize_subtitle_url(str(subtitle.get("subtitle_url") or ""))
            subtitle_json = request_json(subtitle_url, cookie=cookie, referer=referer)
            page_output["outputs"].append(
                write_outputs(
                    output_root=output_root,
                    bvid=bvid,
                    page_index=page_result["page"],
                    subtitle=subtitle,
                    subtitle_json=subtitle_json,
                    formats=formats,
                )
            )
        result["pages"].append(page_output)
    return result


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    parser = build_parser()
    args = parser.parse_args()
    try:
        result = run(args)
    except BilibiliSubtitleError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
