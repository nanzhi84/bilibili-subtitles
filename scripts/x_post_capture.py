#!/usr/bin/env python3
"""Capture X posts by replaying a browser-copied GraphQL cURL request."""

from __future__ import annotations

import argparse
import json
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


DEFAULT_CURL_FILE = ".local/x-request.curl"
DEFAULT_OUTPUT_DIR = "download/x"
DEFAULT_SLEEP_SECONDS = 1.0
REQUEST_TIMEOUT_SECONDS = 30
SUPPORTED_TRANSPORTS = ("curl", "urllib")


class XPostCaptureError(RuntimeError):
    pass


@dataclass(frozen=True)
class CurlTemplate:
    url: str
    headers: dict[str, str]
    cookie: str | None


def configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")


def normalize_windows_curl(text: str) -> str:
    normalized = re.sub(r"\^\s*\r?\n\s*", " ", text.strip())
    return normalized.replace("^", "")


def parse_curl_template(path: Path) -> CurlTemplate:
    if not path.exists():
        raise XPostCaptureError(f"cURL template file does not exist: {path}")

    normalized = normalize_windows_curl(path.read_text(encoding="utf-8-sig"))
    try:
        tokens = shlex.split(normalized, posix=True)
    except ValueError as exc:
        raise XPostCaptureError(f"Could not parse cURL template: {exc}") from exc

    if not tokens or Path(tokens[0]).name.lower() not in {"curl", "curl.exe"}:
        raise XPostCaptureError("Template must start with a curl command")

    url: str | None = None
    headers: dict[str, str] = {}
    cookie: str | None = None
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in {"-H", "--header"}:
            index += 1
            if index >= len(tokens):
                raise XPostCaptureError("Missing value after cURL header option")
            header = tokens[index]
            name, separator, value = header.partition(":")
            if not separator:
                raise XPostCaptureError(f"Invalid header in cURL template: {header}")
            headers[name.strip().lower()] = value.strip()
        elif token in {"-b", "--cookie", "--cookie-jar"}:
            index += 1
            if index >= len(tokens):
                raise XPostCaptureError("Missing value after cURL cookie option")
            cookie = tokens[index].strip()
        elif token.startswith("http://") or token.startswith("https://"):
            url = token
        elif token in {"--url"}:
            index += 1
            if index >= len(tokens):
                raise XPostCaptureError("Missing value after --url")
            url = tokens[index]
        else:
            pass
        index += 1

    if not url:
        raise XPostCaptureError("Could not find request URL in cURL template")
    if "authorization" not in headers:
        raise XPostCaptureError("cURL template is missing the authorization header")
    if not cookie:
        raise XPostCaptureError("cURL template is missing a cookie value")
    return CurlTemplate(url=url, headers=headers, cookie=cookie)


def extract_post_id(value: str) -> str:
    match = re.search(r"(?:status|statuses|i/status)/(\d{5,})", value)
    if match:
        return match.group(1)
    if re.fullmatch(r"\d{5,}", value.strip()):
        return value.strip()
    raise XPostCaptureError(f"Could not find an X post id in: {value}")


def load_targets(args: argparse.Namespace, template: CurlTemplate) -> list[str]:
    raw_targets: list[str] = []
    raw_targets.extend(args.targets or [])
    if args.input_file:
        path = Path(args.input_file)
        if not path.exists():
            raise XPostCaptureError(f"Input file does not exist: {path}")
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#"):
                raw_targets.append(line)

    if not raw_targets:
        raw_targets.append(extract_id_from_template_url(template.url))

    post_ids: list[str] = []
    seen: set[str] = set()
    for raw_target in raw_targets:
        post_id = extract_post_id(raw_target)
        if post_id not in seen:
            post_ids.append(post_id)
            seen.add(post_id)

    if args.max_posts is not None:
        post_ids = post_ids[: args.max_posts]
    return post_ids


def extract_id_from_template_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    params = dict(urllib.parse.parse_qsl(parsed.query))
    variables_text = params.get("variables")
    if not variables_text:
        raise XPostCaptureError("Template URL does not contain GraphQL variables")
    variables = json.loads(variables_text)
    for key in ("tweetId", "focalTweetId"):
        value = variables.get(key)
        if value:
            return str(value)
    raise XPostCaptureError("Template variables do not contain tweetId or focalTweetId")


def rewrite_graphql_url(template_url: str, post_id: str) -> str:
    parsed = urllib.parse.urlsplit(template_url)
    query_items = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    rewritten_items: list[tuple[str, str]] = []

    for key, value in query_items:
        if key != "variables":
            rewritten_items.append((key, value))
            continue
        variables = json.loads(value)
        if "TweetDetail" in parsed.path:
            variables["focalTweetId"] = post_id
        elif "TweetResultByRestId" in parsed.path:
            variables["tweetId"] = post_id
        elif "tweetId" in variables:
            variables["tweetId"] = post_id
        elif "focalTweetId" in variables:
            variables["focalTweetId"] = post_id
        else:
            raise XPostCaptureError("Template variables do not contain a post id field")
        rewritten_items.append(
            ("variables", json.dumps(variables, ensure_ascii=False, separators=(",", ":")))
        )

    query = urllib.parse.urlencode(rewritten_items)
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment)
    )


def headers_for_post(template: CurlTemplate, post_id: str) -> dict[str, str]:
    headers = dict(template.headers)
    headers["referer"] = f"https://x.com/i/status/{post_id}"
    headers.pop("content-length", None)
    headers.pop("host", None)
    return headers


def request_json_with_curl(
    url: str,
    *,
    headers: dict[str, str],
    cookie: str | None,
    timeout: int,
) -> dict[str, Any]:
    command = [
        "curl",
        "-sS",
        "-L",
        "--compressed",
        "--max-time",
        str(timeout),
        url,
    ]
    for name, value in headers.items():
        command.extend(["-H", f"{name}: {value}"])
    if cookie:
        command.extend(["-b", cookie])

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
        raise XPostCaptureError("curl was not found; retry with --transport urllib") from exc

    if completed.returncode != 0:
        raise XPostCaptureError(f"curl exited with code {completed.returncode}: {completed.stderr}")
    return parse_json_response(completed.stdout, url)


def request_json_with_urllib(
    url: str,
    *,
    headers: dict[str, str],
    cookie: str | None,
    timeout: int,
) -> dict[str, Any]:
    request_headers = {name: value for name, value in headers.items()}
    if cookie:
        request_headers["cookie"] = cookie
    request = urllib.request.Request(url, headers=request_headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read().decode("utf-8-sig")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise XPostCaptureError(f"HTTP {exc.code} from X GraphQL: {body[:500]}") from exc
    except urllib.error.URLError as exc:
        raise XPostCaptureError(f"Request failed: {exc.reason}") from exc
    return parse_json_response(payload, url)


def parse_json_response(payload: str, url: str) -> dict[str, Any]:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise XPostCaptureError(f"Response was not JSON for {url}") from exc
    if isinstance(data, dict) and data.get("errors"):
        messages = "; ".join(str(error.get("message", error)) for error in data["errors"])
        raise XPostCaptureError(f"X GraphQL returned errors: {messages}")
    if not isinstance(data, dict):
        raise XPostCaptureError("X GraphQL response was not a JSON object")
    return data


def request_post_payload(
    template: CurlTemplate,
    *,
    post_id: str,
    transport: str,
    timeout: int,
) -> dict[str, Any]:
    url = rewrite_graphql_url(template.url, post_id)
    headers = headers_for_post(template, post_id)
    if transport == "curl":
        return request_json_with_curl(url, headers=headers, cookie=template.cookie, timeout=timeout)
    if transport == "urllib":
        return request_json_with_urllib(url, headers=headers, cookie=template.cookie, timeout=timeout)
    raise XPostCaptureError(f"Unsupported transport: {transport}")


def iter_objects(value: Any) -> Any:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from iter_objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_objects(child)


def unwrap_tweet_node(node: dict[str, Any]) -> dict[str, Any] | None:
    current = node
    visited: set[int] = set()
    while isinstance(current, dict) and id(current) not in visited:
        visited.add(id(current))
        if isinstance(current.get("tweet"), dict):
            current = current["tweet"]
            continue
        if isinstance(current.get("tweet_results"), dict):
            result = current["tweet_results"].get("result")
            if isinstance(result, dict):
                current = result
                continue
        return current
    return None


def find_tweet_node(payload: dict[str, Any], post_id: str) -> dict[str, Any]:
    fallback: dict[str, Any] | None = None
    for item in iter_objects(payload):
        node = unwrap_tweet_node(item)
        if not isinstance(node, dict):
            continue
        legacy = node.get("legacy")
        if isinstance(legacy, dict) and legacy.get("id_str") == post_id:
            return node
        if node.get("rest_id") == post_id and isinstance(legacy, dict):
            return node
        if fallback is None and node.get("rest_id") and isinstance(legacy, dict):
            fallback = node
    if fallback:
        return fallback
    raise XPostCaptureError(f"Could not find post {post_id} in GraphQL response")


def unwrap_user_node(node: Any) -> dict[str, Any] | None:
    current = node
    visited: set[int] = set()
    while isinstance(current, dict) and id(current) not in visited:
        visited.add(id(current))
        if isinstance(current.get("result"), dict):
            current = current["result"]
            continue
        return current
    return None


def extract_user(tweet: dict[str, Any]) -> dict[str, Any]:
    user = unwrap_user_node(((tweet.get("core") or {}).get("user_results") or {}))
    if not isinstance(user, dict):
        return {}
    legacy = user.get("legacy") if isinstance(user.get("legacy"), dict) else {}
    core = user.get("core") if isinstance(user.get("core"), dict) else {}
    avatar = user.get("avatar") if isinstance(user.get("avatar"), dict) else {}
    verification = user.get("verification") if isinstance(user.get("verification"), dict) else {}
    return {
        "id": str(user.get("rest_id") or legacy.get("id_str") or ""),
        "name": core.get("name") or legacy.get("name") or "",
        "screen_name": core.get("screen_name") or legacy.get("screen_name") or "",
        "verified": bool(verification.get("verified") or legacy.get("verified")),
        "verified_type": verification.get("verified_type") or user.get("verified_type") or "",
        "profile_image_url": avatar.get("image_url") or legacy.get("profile_image_url_https") or "",
    }


def extract_text(tweet: dict[str, Any], legacy: dict[str, Any]) -> str:
    note_result = (
        ((tweet.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result")
    )
    if isinstance(note_result, dict) and note_result.get("text"):
        return str(note_result["text"])
    return str(legacy.get("full_text") or legacy.get("text") or "")


def extract_metrics(tweet: dict[str, Any], legacy: dict[str, Any]) -> dict[str, Any]:
    views = tweet.get("views") if isinstance(tweet.get("views"), dict) else {}
    return {
        "replies": legacy.get("reply_count"),
        "reposts": legacy.get("retweet_count"),
        "quotes": legacy.get("quote_count"),
        "likes": legacy.get("favorite_count"),
        "bookmarks": legacy.get("bookmark_count"),
        "views": views.get("count"),
    }


def extract_media(legacy: dict[str, Any]) -> list[dict[str, Any]]:
    media_items = (
        (legacy.get("extended_entities") or {}).get("media")
        or (legacy.get("entities") or {}).get("media")
        or []
    )
    media: list[dict[str, Any]] = []
    for item in media_items:
        if not isinstance(item, dict):
            continue
        video_variants = []
        best_video_url = ""
        best_bitrate = -1
        video_info = item.get("video_info") if isinstance(item.get("video_info"), dict) else {}
        for variant in video_info.get("variants") or []:
            if not isinstance(variant, dict):
                continue
            variant_url = variant.get("url") or ""
            content_type = variant.get("content_type") or ""
            bitrate = int(variant.get("bitrate") or 0)
            video_variants.append(
                {
                    "content_type": content_type,
                    "bitrate": bitrate,
                    "url": variant_url,
                }
            )
            if content_type == "video/mp4" and bitrate > best_bitrate:
                best_bitrate = bitrate
                best_video_url = variant_url
        media.append(
            {
                "type": item.get("type") or "",
                "media_key": item.get("media_key") or "",
                "url": item.get("media_url_https") or item.get("media_url") or "",
                "expanded_url": item.get("expanded_url") or "",
                "display_url": item.get("display_url") or "",
                "best_video_url": best_video_url,
                "video_variants": video_variants,
            }
        )
    return media


def extract_urls(legacy: dict[str, Any]) -> list[dict[str, str]]:
    urls = (legacy.get("entities") or {}).get("urls") or []
    extracted: list[dict[str, str]] = []
    for item in urls:
        if isinstance(item, dict):
            extracted.append(
                {
                    "url": str(item.get("url") or ""),
                    "expanded_url": str(item.get("expanded_url") or ""),
                    "display_url": str(item.get("display_url") or ""),
                }
            )
    return extracted


def summarize_tweet(
    tweet: dict[str, Any],
    *,
    requested_post_id: str,
    include_quote: bool = True,
) -> dict[str, Any]:
    legacy = tweet.get("legacy")
    if not isinstance(legacy, dict):
        raise XPostCaptureError("Tweet node does not contain legacy data")

    post_id = str(tweet.get("rest_id") or legacy.get("id_str") or requested_post_id)
    user = extract_user(tweet)
    screen_name = user.get("screen_name") or ""
    summary: dict[str, Any] = {
        "id": post_id,
        "url": f"https://x.com/{screen_name}/status/{post_id}" if screen_name else "",
        "created_at": legacy.get("created_at") or "",
        "language": legacy.get("lang") or "",
        "text": extract_text(tweet, legacy),
        "author": user,
        "metrics": extract_metrics(tweet, legacy),
        "conversation_id": legacy.get("conversation_id_str") or "",
        "in_reply_to_status_id": legacy.get("in_reply_to_status_id_str") or "",
        "in_reply_to_screen_name": legacy.get("in_reply_to_screen_name") or "",
        "urls": extract_urls(legacy),
        "media": extract_media(legacy),
    }

    if include_quote:
        quoted_status_result = tweet.get("quoted_status_result")
        if isinstance(quoted_status_result, dict):
            try:
                quoted_node = find_tweet_node(quoted_status_result, "")
                summary["quoted_post"] = summarize_tweet(
                    quoted_node, requested_post_id="", include_quote=False
                )
            except XPostCaptureError:
                summary["quoted_post"] = {"available": False}

    return summary


def render_markdown(summary: dict[str, Any]) -> str:
    author = summary.get("author") or {}
    lines = [
        f"# X Post {summary.get('id', '')}",
        "",
        f"- Author: {author.get('name', '')} (@{author.get('screen_name', '')})",
        f"- URL: {summary.get('url', '')}",
        f"- Created: {summary.get('created_at', '')}",
        f"- Language: {summary.get('language', '')}",
        "",
        "## Text",
        "",
        str(summary.get("text") or ""),
        "",
        "## Metrics",
        "",
    ]
    metrics = summary.get("metrics") or {}
    for key in ("replies", "reposts", "quotes", "likes", "bookmarks", "views"):
        lines.append(f"- {key}: {metrics.get(key)}")

    media = summary.get("media") or []
    if media:
        lines.extend(["", "## Media", ""])
        for item in media:
            target_url = item.get("best_video_url") or item.get("url") or item.get("expanded_url")
            lines.append(f"- {item.get('type', '')}: {target_url}")

    urls = summary.get("urls") or []
    if urls:
        lines.extend(["", "## Links", ""])
        for item in urls:
            lines.append(f"- {item.get('display_url')}: {item.get('expanded_url')}")

    quoted = summary.get("quoted_post")
    if isinstance(quoted, dict) and quoted.get("id"):
        quoted_author = quoted.get("author") or {}
        lines.extend(
            [
                "",
                "## Quoted Post",
                "",
                f"- Author: {quoted_author.get('name', '')} (@{quoted_author.get('screen_name', '')})",
                f"- URL: {quoted.get('url', '')}",
                "",
                str(quoted.get("text") or ""),
            ]
        )

    return "\n".join(lines).rstrip() + "\n"


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_post_outputs(output_dir: Path, post_id: str, raw: dict[str, Any]) -> dict[str, Any]:
    tweet = find_tweet_node(raw, post_id)
    summary = summarize_tweet(tweet, requested_post_id=post_id)
    post_dir = output_dir / post_id
    raw_path = post_dir / "raw.json"
    post_path = post_dir / "post.json"
    markdown_path = post_dir / "post.md"
    media_path = post_dir / "media.json"

    write_json(raw_path, raw)
    write_json(post_path, summary)
    write_text(markdown_path, render_markdown(summary))
    write_json(media_path, summary.get("media") or [])

    return {
        "post_id": post_id,
        "url": summary.get("url") or "",
        "text_preview": str(summary.get("text") or "")[:120],
        "files": {
            "raw": str(raw_path.resolve()),
            "post": str(post_path.resolve()),
            "markdown": str(markdown_path.resolve()),
            "media": str(media_path.resolve()),
        },
    }


def capture_posts(args: argparse.Namespace) -> dict[str, Any]:
    curl_file = Path(args.curl_file)
    template = parse_curl_template(curl_file)
    post_ids = load_targets(args, template)
    output_dir = Path(args.output_dir)
    successes: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for index, post_id in enumerate(post_ids):
        try:
            raw = request_post_payload(
                template,
                post_id=post_id,
                transport=args.transport,
                timeout=args.timeout,
            )
            successes.append(write_post_outputs(output_dir, post_id, raw))
        except XPostCaptureError as exc:
            errors.append({"post_id": post_id, "error": str(exc)})
            if args.stop_on_error:
                break
        if index < len(post_ids) - 1 and args.sleep > 0:
            time.sleep(args.sleep)

    summary = {
        "requested": len(post_ids),
        "captured": len(successes),
        "failed": len(errors),
        "outputs": successes,
        "errors": errors,
    }
    write_json(output_dir / "summary.json", summary)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Capture X posts by replaying a browser-copied GraphQL cURL request."
    )
    parser.add_argument("targets", nargs="*", help="X post URLs or numeric post IDs")
    parser.add_argument("--input-file", help="Text file containing one X post URL or id per line")
    parser.add_argument("--curl-file", default=DEFAULT_CURL_FILE, help="Browser-copied cURL file")
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR, help="Output directory")
    parser.add_argument("--max-posts", type=int, help="Limit number of posts to capture")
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
    parser.add_argument(
        "--transport",
        choices=SUPPORTED_TRANSPORTS,
        default="curl",
        help="HTTP transport used to replay the request",
    )
    parser.add_argument("--stop-on-error", action="store_true", help="Stop after the first failure")
    return parser


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()
    try:
        summary = capture_posts(args)
    except (XPostCaptureError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if summary["requested"] > 0 and summary["captured"] == 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
