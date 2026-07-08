#!/usr/bin/env python3
"""Capture Douyin video metadata by replaying a browser-copied API cURL request."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_CURL_FILE = ".local/douyin-aweme-detail.curl"
DEFAULT_OUTPUT_DIR = "download/douyin"
DEFAULT_SLEEP_SECONDS = 1.0
REQUEST_TIMEOUT_SECONDS = 30
DEFAULT_DOWNLOAD_FIELDS = ("video.play_addr", "video.play_addr_h264", "video.download_addr")
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
)
MOBILE_USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)
TARGET_QUERY_KEYS = {
    "aweme_id",
    "aweme_ids",
    "item_id",
    "item_ids",
    "locate_item_id",
    "modal_id",
    "group_id",
}
TARGET_BODY_KEYS = TARGET_QUERY_KEYS | {"ids"}
SIGNED_QUERY_KEYS = {"a_bogus", "msToken", "verifyFp", "fp", "webid"}
TEXT_KEY_HINTS = (
    "desc",
    "title",
    "caption",
    "subtitle",
    "sub_title",
    "ocr",
    "asr",
    "transcript",
    "recognition",
    "text",
)


class DouyinCaptureError(RuntimeError):
    pass


@dataclass(frozen=True)
class CurlTemplate:
    method: str
    url: str
    headers: dict[str, str]
    cookie: str | None
    body: str | None


@dataclass(frozen=True)
class RequestPayload:
    method: str
    url: str
    headers: dict[str, str]
    cookie: str | None
    body: str | None
    warnings: tuple[str, ...]


def configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")


def normalize_curl_command(text: str) -> str:
    normalized = re.sub(r"\\\s*\r?\n\s*", " ", text.strip())
    normalized = re.sub(r"\^\s*\r?\n\s*", " ", normalized)
    return normalized.replace("^", "")


def parse_curl_template(path: Path) -> CurlTemplate:
    if not path.exists():
        raise DouyinCaptureError(f"cURL template file does not exist: {path}")

    normalized = normalize_curl_command(path.read_text(encoding="utf-8-sig"))
    try:
        tokens = shlex.split(normalized, posix=True)
    except ValueError as exc:
        raise DouyinCaptureError(f"Could not parse cURL template: {exc}") from exc

    if not tokens or Path(tokens[0]).name.lower() not in {"curl", "curl.exe"}:
        raise DouyinCaptureError("Template must start with a curl command")

    url: str | None = None
    headers: dict[str, str] = {}
    cookie: str | None = None
    body_parts: list[str] = []
    method: str | None = None
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in {"-H", "--header"}:
            index += 1
            header = require_option_value(tokens, index, token)
            name, separator, value = header.partition(":")
            if not separator:
                raise DouyinCaptureError(f"Invalid header in cURL template: {header}")
            header_name = name.strip().lower()
            header_value = value.strip()
            if header_name == "cookie":
                cookie = header_value
            else:
                headers[header_name] = header_value
        elif token in {"-A", "--user-agent"}:
            index += 1
            headers["user-agent"] = require_option_value(tokens, index, token)
        elif token in {"-e", "--referer"}:
            index += 1
            headers["referer"] = require_option_value(tokens, index, token)
        elif token in {"-b", "--cookie", "--cookie-jar"}:
            index += 1
            cookie = parse_cookie_argument(require_option_value(tokens, index, token))
        elif token in {"-X", "--request"}:
            index += 1
            method = require_option_value(tokens, index, token).upper()
        elif token.startswith("-X") and len(token) > 2:
            method = token[2:].upper()
        elif token == "--url":
            index += 1
            url = require_option_value(tokens, index, token)
        elif token in {
            "-d",
            "--data",
            "--data-raw",
            "--data-binary",
            "--data-ascii",
            "--data-urlencode",
        }:
            index += 1
            body_parts.append(require_option_value(tokens, index, token))
            method = method or "POST"
        elif token.startswith("http://") or token.startswith("https://"):
            url = token
        else:
            pass
        index += 1

    if not url:
        raise DouyinCaptureError("Could not find request URL in cURL template")

    body = "&".join(body_parts) if body_parts else None
    method = method or ("POST" if body else "GET")
    return CurlTemplate(method=method, url=url, headers=headers, cookie=cookie, body=body)


def require_option_value(tokens: list[str], index: int, option: str) -> str:
    if index >= len(tokens):
        raise DouyinCaptureError(f"Missing value after cURL option {option}")
    return tokens[index]


def parse_cookie_argument(value: str) -> str:
    candidate = value.strip()
    if "=" not in candidate and Path(candidate).exists():
        return parse_cookie_text(Path(candidate).read_text(encoding="utf-8"))
    return candidate


def parse_cookie_text(text: str) -> str:
    text = text.strip()
    if not text:
        return ""

    header_match = re.search(r"(?im)^\s*(?:-H\s+)?['\"]?Cookie:\s*([^'\"\r\n]+)", text)
    if header_match:
        return header_match.group(1).strip()

    one_line = " ".join(line.strip() for line in text.splitlines() if line.strip())
    if "=" in one_line and ";" in one_line and "\t" not in text:
        return one_line.removeprefix("Cookie:").strip()

    cookies: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("\t")]
        if len(parts) >= 7:
            name, value = parts[-2], parts[-1]
        elif len(parts) >= 2:
            name, value = parts[0], parts[1]
        else:
            continue
        if re.fullmatch(r"[A-Za-z0-9_%.-]+", name) and value:
            cookies.append(f"{name}={value}")
    return "; ".join(cookies)


def load_cookie_override(args: argparse.Namespace) -> str | None:
    if args.cookie:
        cookie = parse_cookie_text(args.cookie)
    elif args.cookie_file:
        path = Path(args.cookie_file)
        if not path.exists():
            raise DouyinCaptureError(f"Cookie file does not exist: {path}")
        cookie = parse_cookie_text(path.read_text(encoding="utf-8"))
    else:
        cookie = parse_cookie_text(os.environ.get("DOUYIN_COOKIE", ""))
    return cookie or None


def extract_urls(value: str) -> list[str]:
    urls = re.findall(r"https?://[^\s，。！？）)】>\"']+", value)
    return [url.rstrip(".,;:!?)）】]") for url in urls]


def extract_aweme_id_from_text(value: str) -> str | None:
    text = urllib.parse.unquote(value.strip())
    if re.fullmatch(r"\d{10,25}", text):
        return text

    url_candidates = [text, *extract_urls(text)]
    for candidate in url_candidates:
        parsed = urllib.parse.urlsplit(candidate)
        query = urllib.parse.parse_qs(parsed.query)
        for key in ("aweme_id", "item_id", "locate_item_id", "modal_id", "group_id"):
            for item in query.get(key, []):
                match = re.search(r"\d{10,25}", item)
                if match:
                    return match.group(0)
        for key in ("aweme_ids", "item_ids", "ids"):
            for item in query.get(key, []):
                match = re.search(r"\d{10,25}", item)
                if match:
                    return match.group(0)
        match = re.search(r"/(?:video|note|share/video)/(\d{10,25})(?:[/?#]|$)", candidate)
        if match:
            return match.group(1)

    named_match = re.search(
        r"(?:aweme_id|item_id|locate_item_id|modal_id|group_id|item_ids|aweme_ids|ids)[=:]\s*"
        r"(?:\[)?['\"]?(\d{10,25})",
        text,
    )
    if named_match:
        return named_match.group(1)
    return None


def extract_aweme_ids_from_text(value: str) -> list[str]:
    text = urllib.parse.unquote(value.strip())
    candidates = [text, *extract_urls(text)]
    ids: list[str] = []
    seen: set[str] = set()

    for candidate in candidates:
        parsed = urllib.parse.urlsplit(candidate)
        query = urllib.parse.parse_qs(parsed.query)
        for key in sorted(TARGET_BODY_KEYS):
            for item in query.get(key, []):
                for match in re.findall(r"\d{10,25}", item):
                    if match not in seen:
                        ids.append(match)
                        seen.add(match)
        for match in re.findall(r"/(?:video|note|share/video)/(\d{10,25})(?:[/?#]|$)", candidate):
            if match not in seen:
                ids.append(match)
                seen.add(match)

    named_pattern = (
        r"(?:aweme_id|item_id|locate_item_id|modal_id|group_id|item_ids|aweme_ids|ids)"
        r"[=:]\s*(?:\[)?['\"]?(\d{10,25})"
    )
    for match in re.findall(named_pattern, text):
        if match not in seen:
            ids.append(match)
            seen.add(match)
    return ids


def resolve_douyin_redirect(url: str, *, timeout: int) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": MOBILE_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = response.geturl()
            body = response.read(200_000).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        final_url = exc.geturl()
        body = exc.read(200_000).decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        raise DouyinCaptureError(f"Could not resolve Douyin URL {url}: {exc.reason}") from exc

    for candidate in (final_url, body):
        aweme_id = extract_aweme_id_from_text(candidate)
        if aweme_id:
            return aweme_id
    raise DouyinCaptureError(f"Could not find an aweme_id after resolving: {url}")


def resolve_target_id(value: str, *, timeout: int) -> str:
    direct = extract_aweme_id_from_text(value)
    if direct:
        return direct
    urls = extract_urls(value)
    if not urls and value.strip().startswith(("http://", "https://")):
        urls = [value.strip()]
    for url in urls:
        resolved = resolve_douyin_redirect(url, timeout=timeout)
        if resolved:
            return resolved
    raise DouyinCaptureError(f"Could not find a Douyin aweme_id in: {value}")


def load_targets(args: argparse.Namespace, template: CurlTemplate | None) -> list[str]:
    raw_targets: list[str] = []
    raw_targets.extend(args.targets or [])
    if args.input_file:
        path = Path(args.input_file)
        if not path.exists():
            raise DouyinCaptureError(f"Input file does not exist: {path}")
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#"):
                raw_targets.append(line)

    if not raw_targets and template:
        for candidate in (template.url, template.body or ""):
            aweme_id = extract_aweme_id_from_text(candidate)
            if aweme_id:
                raw_targets.append(aweme_id)
                break

    if not raw_targets:
        raise DouyinCaptureError("No Douyin targets were provided")

    aweme_ids: list[str] = []
    seen: set[str] = set()
    for raw_target in raw_targets:
        aweme_id = resolve_target_id(raw_target, timeout=args.timeout)
        if aweme_id not in seen:
            aweme_ids.append(aweme_id)
            seen.add(aweme_id)

    if args.max_videos is not None:
        aweme_ids = aweme_ids[: args.max_videos]
    return aweme_ids


def classify_douyin_endpoint(path: str, *, has_target_id: bool) -> tuple[str, bool, str]:
    if "/aweme/v1/web/aweme/detail/" in path:
        return (
            "aweme_detail",
            has_target_id,
            "Best single-video request. It should contain aweme_id or item_id.",
        )
    if "/aweme/v1/web/multi/aweme/detail/" in path:
        return (
            "multi_aweme_detail",
            has_target_id,
            "Good batch/detail request. It should contain aweme_ids or item_ids.",
        )
    if "/aweme/v1/web/aweme/post/" in path:
        return (
            "profile_post",
            has_target_id,
            "Usable on profile/modal pages when the URL contains locate_item_id for the visible video.",
        )
    if "/aweme/v1/web/related/" in path:
        return (
            "related",
            False,
            "Usually related recommendations, not the exact visible video. Prefer post or detail.",
        )
    if "/aweme/v1/web/" in path:
        return (
            "other_aweme_web_api",
            has_target_id,
            "Possible Douyin API request. Use only if it returns aweme_detail or aweme_list.",
        )
    if path.startswith(("/video/", "/user/")) or path in {"", "/"}:
        return (
            "document_navigation",
            False,
            "This is a page navigation request. Copy a Fetch/XHR API row instead.",
        )
    return (
        "unsupported",
        False,
        "Not a known Douyin video metadata request. Copy a 200 xhr row named post, aweme/detail, or multi/aweme/detail.",
    )


def inspect_curl_template(template: CurlTemplate) -> dict[str, Any]:
    parsed = urllib.parse.urlsplit(template.url)
    query = urllib.parse.parse_qs(parsed.query)
    target_ids = extract_aweme_ids_from_text(template.url)
    body_target_ids = extract_aweme_ids_from_text(template.body or "")
    for item_id in body_target_ids:
        if item_id not in target_ids:
            target_ids.append(item_id)

    endpoint_type, usable, reason = classify_douyin_endpoint(
        parsed.path,
        has_target_id=bool(target_ids),
    )
    target_query_keys = sorted((set(query) & TARGET_BODY_KEYS) | ({"ids"} & set(query)))
    signed_keys = sorted(set(query) & SIGNED_QUERY_KEYS)
    recommendation = (
        "This cURL looks usable. Save it under .local/douyin-aweme-detail.curl and run capture."
        if usable
        else "Ask the user to copy a better Fetch/XHR row before trying capture."
    )
    if usable and signed_keys:
        recommendation += " Keep the copied request fresh; signed query parameters can expire."

    return {
        "ok": usable,
        "endpoint_type": endpoint_type,
        "method": template.method,
        "host": parsed.netloc,
        "path": parsed.path,
        "target_ids": target_ids,
        "target_query_keys": target_query_keys,
        "contains_cookie": bool(template.cookie),
        "signed_query_keys": signed_keys,
        "has_request_body": bool(template.body),
        "reason": reason,
        "recommendation": recommendation,
        "copy_hint": (
            "In Chrome DevTools: Network > Fetch/XHR > filter by the video id; copy a 200 xhr row "
            "named post/?... with locate_item_id, aweme/detail, or multi/aweme/detail as cURL (bash)."
        ),
    }


def rewrite_target_value(key: str, aweme_id: str) -> str:
    if key in {"aweme_ids", "item_ids", "ids"}:
        return f"[{aweme_id}]"
    return aweme_id


def rewrite_url_for_target(template_url: str, aweme_id: str) -> tuple[str, list[str], list[str]]:
    parsed = urllib.parse.urlsplit(template_url)
    query_items = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    rewritten_items: list[tuple[str, str]] = []
    original_ids: list[str] = []
    warnings: list[str] = []
    changed = False

    for key, value in query_items:
        if key in TARGET_QUERY_KEYS:
            original_ids.extend(re.findall(r"\d{10,25}", value))
            rewritten_items.append((key, rewrite_target_value(key, aweme_id)))
            changed = True
        else:
            rewritten_items.append((key, value))

    path = parsed.path
    path_match = re.search(r"/(?:video|note|share/video)/(\d{10,25})(?=/|$)", path)
    if path_match:
        original_ids.append(path_match.group(1))
        path = path.replace(path_match.group(1), aweme_id, 1)
        changed = True

    if not changed and "aweme/detail" in path:
        rewritten_items.append(("aweme_id", aweme_id))
        changed = True

    signed_keys = {key for key, _value in query_items if key in SIGNED_QUERY_KEYS}
    if signed_keys and any(original_id != aweme_id for original_id in original_ids):
        warnings.append(
            "template URL contains signed Douyin query parameters; "
            "rewriting aweme_id may fail, so copy a fresh Network cURL for this video if needed"
        )

    query = urllib.parse.urlencode(rewritten_items)
    rewritten_url = urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, path, query, parsed.fragment)
    )
    return rewritten_url, original_ids, warnings


def rewrite_json_body(value: Any, aweme_id: str) -> tuple[Any, bool]:
    changed = False
    if isinstance(value, dict):
        rewritten: dict[str, Any] = {}
        for key, child in value.items():
            if key in TARGET_BODY_KEYS:
                changed = True
                if key in {"aweme_ids", "item_ids", "ids"}:
                    rewritten[key] = [aweme_id]
                else:
                    rewritten[key] = aweme_id
                continue
            rewritten_child, child_changed = rewrite_json_body(child, aweme_id)
            rewritten[key] = rewritten_child
            changed = changed or child_changed
        return rewritten, changed
    if isinstance(value, list):
        rewritten_list = []
        for child in value:
            rewritten_child, child_changed = rewrite_json_body(child, aweme_id)
            rewritten_list.append(rewritten_child)
            changed = changed or child_changed
        return rewritten_list, changed
    return value, changed


def rewrite_body_for_target(body: str | None, aweme_id: str) -> str | None:
    if not body:
        return body

    stripped = body.strip()
    if stripped.startswith(("{", "[")):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            parsed = None
        if parsed is not None:
            rewritten, changed = rewrite_json_body(parsed, aweme_id)
            if changed:
                return json.dumps(rewritten, ensure_ascii=False, separators=(",", ":"))

    form_items = urllib.parse.parse_qsl(body, keep_blank_values=True)
    if form_items:
        changed = False
        rewritten_items: list[tuple[str, str]] = []
        for key, value in form_items:
            if key in TARGET_BODY_KEYS:
                rewritten_items.append((key, rewrite_target_value(key, aweme_id)))
                changed = True
            else:
                rewritten_items.append((key, value))
        if changed:
            return urllib.parse.urlencode(rewritten_items)

    rewritten = re.sub(
        r"((?:aweme_id|item_id|locate_item_id|modal_id|group_id|item_ids|aweme_ids|ids)[=:]\s*"
        r"(?:\[)?['\"]?)\d{10,25}",
        rf"\g<1>{aweme_id}",
        body,
    )
    return rewritten


def request_payload_for_target(
    template: CurlTemplate,
    *,
    aweme_id: str,
    cookie_override: str | None,
    keep_referer: bool,
) -> RequestPayload:
    url, _original_ids, url_warnings = rewrite_url_for_target(template.url, aweme_id)
    headers = dict(template.headers)
    headers.pop("content-length", None)
    headers.pop("host", None)
    headers.pop("accept-encoding", None)
    headers.setdefault("user-agent", USER_AGENT)
    if not keep_referer:
        headers["referer"] = f"https://www.douyin.com/video/{aweme_id}"
    body = rewrite_body_for_target(template.body, aweme_id)
    return RequestPayload(
        method=template.method,
        url=url,
        headers=headers,
        cookie=cookie_override or template.cookie,
        body=body,
        warnings=tuple(url_warnings),
    )


def request_json_with_curl(payload: RequestPayload, *, timeout: int) -> dict[str, Any]:
    command = [
        "curl",
        "-sS",
        "-L",
        "--compressed",
        "--max-time",
        str(timeout),
        "-X",
        payload.method,
        payload.url,
    ]
    for name, value in payload.headers.items():
        command.extend(["-H", f"{name}: {value}"])
    if payload.cookie:
        command.extend(["-b", payload.cookie])
    if payload.body is not None:
        command.extend(["--data-raw", payload.body])

    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise DouyinCaptureError("curl was not found") from exc

    if completed.returncode != 0:
        raise DouyinCaptureError(
            f"curl exited with code {completed.returncode}: {completed.stderr.strip()}"
        )
    return parse_json_response(completed.stdout, payload.url)


def parse_json_response(payload: str, url: str) -> dict[str, Any]:
    text = payload.strip()
    if not text:
        raise DouyinCaptureError(f"Empty response for {url}")
    if text.startswith("<"):
        raise DouyinCaptureError(
            "Response was HTML instead of JSON. Copy a Fetch/XHR Douyin API request, "
            "not the document navigation request."
        )

    jsonp_match = re.fullmatch(r"[\w$.]+\((.*)\)\s*;?", text, flags=re.DOTALL)
    if jsonp_match:
        text = jsonp_match.group(1)

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DouyinCaptureError(f"Response was not JSON for {url}") from exc
    if not isinstance(data, dict):
        raise DouyinCaptureError("Douyin response was not a JSON object")
    return data


def iter_objects(value: Any) -> Any:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from iter_objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_objects(child)


def looks_like_aweme(node: dict[str, Any]) -> bool:
    return bool({"desc", "video", "author", "statistics", "music"} & set(node))


def find_aweme_node(payload: dict[str, Any], aweme_id: str) -> dict[str, Any]:
    fallback: dict[str, Any] | None = None
    for item in iter_objects(payload):
        item_id = str(item.get("aweme_id") or item.get("item_id") or "")
        if item_id == aweme_id and looks_like_aweme(item):
            return item
        if item_id == aweme_id and fallback is None:
            fallback = item
        if fallback is None and item_id and looks_like_aweme(item):
            fallback = item
    if fallback:
        return fallback

    status_code = payload.get("status_code")
    status_msg = payload.get("status_msg") or payload.get("message") or payload.get("status_msg_extra")
    if status_code not in (None, 0, "0"):
        raise DouyinCaptureError(f"Douyin API returned status_code={status_code}: {status_msg}")
    raise DouyinCaptureError(f"Could not find aweme_id {aweme_id} in Douyin response")


def pick_url(value: Any) -> str:
    urls = extract_url_list(value)
    return urls[0] if urls else ""


def extract_url_list(value: Any) -> list[str]:
    if isinstance(value, dict):
        raw_urls = value.get("url_list") or value.get("urls") or []
    elif isinstance(value, list):
        raw_urls = value
    else:
        raw_urls = []
    urls: list[str] = []
    for raw_url in raw_urls:
        if isinstance(raw_url, str) and raw_url.startswith(("http://", "https://")):
            urls.append(raw_url)
    return urls


def extract_author(aweme: dict[str, Any]) -> dict[str, Any]:
    author = aweme.get("author") if isinstance(aweme.get("author"), dict) else {}
    avatar = author.get("avatar_thumb") if isinstance(author.get("avatar_thumb"), dict) else {}
    return {
        "uid": str(author.get("uid") or ""),
        "sec_uid": str(author.get("sec_uid") or ""),
        "short_id": str(author.get("short_id") or ""),
        "unique_id": str(author.get("unique_id") or ""),
        "nickname": str(author.get("nickname") or ""),
        "signature": str(author.get("signature") or ""),
        "avatar_url": pick_url(avatar),
    }


def extract_statistics(aweme: dict[str, Any]) -> dict[str, Any]:
    statistics = aweme.get("statistics") if isinstance(aweme.get("statistics"), dict) else {}
    return {
        "digg_count": statistics.get("digg_count"),
        "comment_count": statistics.get("comment_count"),
        "collect_count": statistics.get("collect_count"),
        "share_count": statistics.get("share_count"),
        "play_count": statistics.get("play_count"),
        "download_count": statistics.get("download_count"),
    }


def extract_hashtags(aweme: dict[str, Any]) -> list[str]:
    hashtags: list[str] = []
    for item in aweme.get("text_extra") or []:
        if not isinstance(item, dict):
            continue
        name = item.get("hashtag_name")
        if isinstance(name, str) and name and name not in hashtags:
            hashtags.append(name)
    desc = str(aweme.get("desc") or "")
    for match in re.findall(r"#([A-Za-z0-9_\u4e00-\u9fff-]+)", desc):
        if match not in hashtags:
            hashtags.append(match)
    return hashtags


def extract_music(aweme: dict[str, Any]) -> dict[str, Any]:
    music = aweme.get("music") if isinstance(aweme.get("music"), dict) else {}
    play_url = music.get("play_url") if isinstance(music.get("play_url"), dict) else {}
    cover = music.get("cover_thumb") if isinstance(music.get("cover_thumb"), dict) else {}
    return {
        "id": str(music.get("id") or music.get("mid") or ""),
        "title": str(music.get("title") or ""),
        "author": str(music.get("author") or ""),
        "play_url": pick_url(play_url),
        "cover_url": pick_url(cover),
    }


def extract_media(aweme: dict[str, Any]) -> list[dict[str, Any]]:
    media: list[dict[str, Any]] = []
    video = aweme.get("video") if isinstance(aweme.get("video"), dict) else {}
    for key in (
        "play_addr",
        "play_addr_h264",
        "download_addr",
        "cover",
        "dynamic_cover",
        "origin_cover",
    ):
        urls = extract_url_list(video.get(key))
        if not urls:
            continue
        media.append(
            {
                "kind": "video" if "addr" in key else "cover",
                "field": f"video.{key}",
                "best_url": urls[0],
                "url_list": urls,
            }
        )

    for index, image in enumerate(aweme.get("images") or []):
        if not isinstance(image, dict):
            continue
        urls = extract_url_list(image)
        if not urls:
            urls = extract_url_list(image.get("url_list"))
        if urls:
            media.append(
                {
                    "kind": "image",
                    "field": f"images[{index}]",
                    "best_url": urls[0],
                    "url_list": urls,
                }
            )
    return media


def parse_download_fields(values: list[str] | None) -> tuple[str, ...]:
    if not values:
        return DEFAULT_DOWNLOAD_FIELDS
    fields: list[str] = []
    for value in values:
        for item in value.split(","):
            item = item.strip()
            if item and item not in fields:
                fields.append(item)
    return tuple(fields) or DEFAULT_DOWNLOAD_FIELDS


def select_video_media(
    summary: dict[str, Any],
    *,
    preferred_fields: tuple[str, ...],
) -> dict[str, Any]:
    media = [item for item in summary.get("media") or [] if item.get("kind") == "video"]
    if not media:
        raise DouyinCaptureError("No downloadable video URL was present in the API response")
    for field in preferred_fields:
        for item in media:
            if item.get("field") == field and item.get("best_url"):
                return item
    for item in media:
        if item.get("best_url"):
            return item
    raise DouyinCaptureError("Video media entries did not contain URLs")


def safe_filename_part(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._") or "media"


def extension_for_media(item: dict[str, Any]) -> str:
    url = str(item.get("best_url") or "")
    path = urllib.parse.urlsplit(url).path.lower()
    match = re.search(r"\.(mp4|mov|m4v|webm)(?:$|[._-])", path)
    if match:
        return f".{match.group(1)}"
    return ".mp4" if item.get("kind") == "video" else ".bin"


def download_media_file(
    *,
    media_item: dict[str, Any],
    output_dir: Path,
    aweme_id: str,
    request_payload: RequestPayload,
    timeout: int,
) -> dict[str, Any]:
    url = str(media_item.get("best_url") or "")
    if not url:
        raise DouyinCaptureError("Selected media item did not contain a URL")

    field = str(media_item.get("field") or "video")
    target = output_dir / f"{aweme_id}_{safe_filename_part(field)}{extension_for_media(media_item)}"
    target.parent.mkdir(parents=True, exist_ok=True)

    command = [
        "curl",
        "-fL",
        "--compressed",
        "--retry",
        "2",
        "--max-time",
        str(timeout),
        "-o",
        str(target),
        url,
    ]
    user_agent = request_payload.headers.get("user-agent") or USER_AGENT
    referer = request_payload.headers.get("referer") or f"https://www.douyin.com/video/{aweme_id}"
    command.extend(["-H", f"user-agent: {user_agent}"])
    command.extend(["-H", f"referer: {referer}"])
    if request_payload.cookie:
        command.extend(["-b", request_payload.cookie])

    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise DouyinCaptureError("curl was not found") from exc

    if completed.returncode != 0:
        if target.exists():
            target.unlink()
        raise DouyinCaptureError(
            f"media download failed with curl code {completed.returncode}: "
            f"{completed.stderr.strip()}"
        )
    return {
        "field": field,
        "url": url,
        "file": str(target.resolve()),
        "bytes": target.stat().st_size if target.exists() else 0,
    }


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def is_text_candidate(path: tuple[str, ...], value: str) -> bool:
    if not value:
        return False
    lowered_key = path[-1].lower() if path else ""
    if not any(hint in lowered_key for hint in TEXT_KEY_HINTS):
        return False
    text = clean_text(value)
    if len(text) < 2 or len(text) > 2000:
        return False
    if text.startswith(("http://", "https://", "//")):
        return False
    if re.fullmatch(r"[\d\s:.,_-]+", text):
        return False
    return True


def extract_text_candidates(aweme: dict[str, Any]) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()

    def visit(value: Any, path: tuple[str, ...]) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, (*path, str(key)))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, (*path, str(index)))
        elif isinstance(value, str) and is_text_candidate(path, value):
            text = clean_text(value)
            if text not in seen:
                seen.add(text)
                candidates.append({"path": ".".join(path), "text": text})

    visit(aweme, ())
    return candidates[:40]


def summarize_aweme(aweme: dict[str, Any], requested_aweme_id: str) -> dict[str, Any]:
    aweme_id = str(aweme.get("aweme_id") or aweme.get("item_id") or requested_aweme_id)
    return {
        "id": aweme_id,
        "url": f"https://www.douyin.com/video/{aweme_id}",
        "desc": str(aweme.get("desc") or ""),
        "create_time": aweme.get("create_time"),
        "duration_ms": (aweme.get("video") or {}).get("duration")
        if isinstance(aweme.get("video"), dict)
        else None,
        "author": extract_author(aweme),
        "statistics": extract_statistics(aweme),
        "hashtags": extract_hashtags(aweme),
        "music": extract_music(aweme),
        "media": extract_media(aweme),
        "text_candidates": extract_text_candidates(aweme),
    }


def render_markdown(summary: dict[str, Any]) -> str:
    author = summary.get("author") or {}
    statistics = summary.get("statistics") or {}
    lines = [
        f"# Douyin Video {summary.get('id', '')}",
        "",
        f"- URL: {summary.get('url', '')}",
        f"- Author: {author.get('nickname', '')} ({author.get('unique_id') or author.get('short_id')})",
        f"- Created: {summary.get('create_time')}",
        f"- Duration ms: {summary.get('duration_ms')}",
        "",
        "## Description",
        "",
        str(summary.get("desc") or ""),
        "",
        "## Metrics",
        "",
    ]
    for key in ("digg_count", "comment_count", "collect_count", "share_count", "play_count"):
        lines.append(f"- {key}: {statistics.get(key)}")

    hashtags = summary.get("hashtags") or []
    if hashtags:
        lines.extend(["", "## Hashtags", ""])
        lines.extend(f"- #{tag}" for tag in hashtags)

    text_candidates = summary.get("text_candidates") or []
    if text_candidates:
        lines.extend(["", "## Script Candidates", ""])
        for item in text_candidates:
            lines.append(f"- {item.get('path')}: {item.get('text')}")

    media = summary.get("media") or []
    if media:
        lines.extend(["", "## Media", ""])
        for item in media:
            lines.append(f"- {item.get('field')}: {item.get('best_url')}")

    return "\n".join(lines).rstrip() + "\n"


def render_script_text(summary: dict[str, Any]) -> str:
    lines = [
        f"Douyin: {summary.get('url', '')}",
        f"Author: {(summary.get('author') or {}).get('nickname', '')}",
        "",
        "Description:",
        str(summary.get("desc") or ""),
        "",
        "Script/Text candidates:",
    ]
    desc = clean_text(str(summary.get("desc") or ""))
    for item in summary.get("text_candidates") or []:
        text = clean_text(str(item.get("text") or ""))
        if text and text != desc:
            lines.append(f"[{item.get('path')}] {text}")
    return "\n".join(lines).rstrip() + "\n"


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_video_outputs(
    output_dir: Path,
    aweme_id: str,
    raw: dict[str, Any],
    *,
    download_media: bool,
    download_fields: tuple[str, ...],
    request_payload: RequestPayload,
    timeout: int,
) -> dict[str, Any]:
    video_dir = output_dir / aweme_id
    raw_path = video_dir / "raw.json"
    write_json(raw_path, raw)

    aweme = find_aweme_node(raw, aweme_id)
    summary = summarize_aweme(aweme, requested_aweme_id=aweme_id)
    downloads: list[dict[str, Any]] = []
    if download_media:
        media_item = select_video_media(summary, preferred_fields=download_fields)
        downloads.append(
            download_media_file(
                media_item=media_item,
                output_dir=video_dir,
                aweme_id=aweme_id,
                request_payload=request_payload,
                timeout=timeout,
            )
        )
        summary["downloads"] = downloads

    video_path = video_dir / "video.json"
    markdown_path = video_dir / "video.md"
    media_path = video_dir / "media.json"
    script_path = video_dir / "script.txt"

    write_json(video_path, summary)
    write_text(markdown_path, render_markdown(summary))
    write_json(media_path, summary.get("media") or [])
    write_text(script_path, render_script_text(summary))

    return {
        "aweme_id": aweme_id,
        "url": summary.get("url") or "",
        "desc_preview": str(summary.get("desc") or "")[:120],
        "files": {
            "raw": str(raw_path.resolve()),
            "video": str(video_path.resolve()),
            "markdown": str(markdown_path.resolve()),
            "media": str(media_path.resolve()),
            "script": str(script_path.resolve()),
        },
        "downloads": downloads,
    }


def capture_videos(args: argparse.Namespace) -> dict[str, Any]:
    if args.inspect_curl:
        template = parse_curl_template(Path(args.curl_file))
        return inspect_curl_template(template)

    if args.resolve_only:
        template = None
        if not args.targets and not args.input_file and Path(args.curl_file).exists():
            template = parse_curl_template(Path(args.curl_file))
        aweme_ids = load_targets(args, template=template)
        return {"resolved": len(aweme_ids), "aweme_ids": aweme_ids}

    template = parse_curl_template(Path(args.curl_file))
    cookie_override = load_cookie_override(args)
    aweme_ids = load_targets(args, template=template)
    output_dir = Path(args.output_dir)
    download_fields = parse_download_fields(args.download_field)
    successes: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    for index, aweme_id in enumerate(aweme_ids):
        try:
            payload = request_payload_for_target(
                template,
                aweme_id=aweme_id,
                cookie_override=cookie_override,
                keep_referer=args.keep_referer,
            )
            for warning in payload.warnings:
                warnings.append({"aweme_id": aweme_id, "warning": warning})
            raw = request_json_with_curl(payload, timeout=args.timeout)
            successes.append(
                write_video_outputs(
                    output_dir,
                    aweme_id,
                    raw,
                    download_media=args.download_media,
                    download_fields=download_fields,
                    request_payload=payload,
                    timeout=args.timeout,
                )
            )
        except (DouyinCaptureError, json.JSONDecodeError) as exc:
            errors.append({"aweme_id": aweme_id, "error": str(exc)})
            if args.stop_on_error:
                break
        if index < len(aweme_ids) - 1 and args.sleep > 0:
            time.sleep(args.sleep)

    summary = {
        "requested": len(aweme_ids),
        "captured": len(successes),
        "failed": len(errors),
        "outputs": successes,
        "errors": errors,
        "warnings": warnings,
    }
    write_json(output_dir / "summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Capture Douyin video metadata by replaying a browser-copied API cURL request."
    )
    parser.add_argument(
        "targets",
        nargs="*",
        help="Douyin video URLs, short-share URLs/text, or numeric aweme IDs",
    )
    parser.add_argument("--input-file", help="Text file containing one Douyin target per line")
    parser.add_argument("--curl-file", default=DEFAULT_CURL_FILE, help="Browser-copied cURL file")
    parser.add_argument("--cookie", help="Raw Cookie header value. Prefer --cookie-file.")
    parser.add_argument("--cookie-file", help="File containing Cookie, cURL, or cookie table rows")
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR, help="Output directory")
    parser.add_argument("--max-videos", type=int, help="Limit number of videos to capture")
    parser.add_argument(
        "--sleep",
        type=float,
        default=DEFAULT_SLEEP_SECONDS,
        help="Seconds to wait between requests",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=REQUEST_TIMEOUT_SECONDS,
        help="Per-request timeout in seconds",
    )
    parser.add_argument("--resolve-only", action="store_true", help="Resolve targets to aweme IDs only")
    parser.add_argument(
        "--inspect-curl",
        action="store_true",
        help="Validate a browser-copied Douyin cURL file without sending the request",
    )
    parser.add_argument(
        "--download-media",
        action="store_true",
        help="Download the first selected video media URL into the video output directory",
    )
    parser.add_argument(
        "--download-field",
        action="append",
        help=(
            "Preferred media field to download, repeatable or comma-separated. "
            "Default: video.play_addr, video.play_addr_h264, video.download_addr"
        ),
    )
    parser.add_argument("--keep-referer", action="store_true", help="Keep the copied request referer")
    parser.add_argument("--stop-on-error", action="store_true", help="Stop after the first failure")
    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()
    try:
        summary = capture_videos(args)
    except (DouyinCaptureError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if (
        "requested" in summary
        and not args.resolve_only
        and not args.inspect_curl
        and summary["requested"] > 0
        and summary["captured"] == 0
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
