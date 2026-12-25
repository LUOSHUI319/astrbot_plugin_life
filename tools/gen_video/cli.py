#!/usr/bin/env python3
"""Ask a vision-language model about a video over an OpenAI/DashScope-compatible API.

Sends {"model": ..., "messages": [{"role": "user", "content": ...}]} and prints
the raw JSON body that comes back.
"""
import argparse
import base64
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request

DEFAULT_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen-vl-max"
DEFAULT_PROMPT = "Describe what happens in this video."
VIDEO_MIME = {
    ".mp4": "video/mp4",
    ".m4v": "video/x-m4v",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".flv": "video/x-flv",
    ".mpeg": "video/mpeg",
    ".mpg": "video/mpeg",
}


def video_url(value, max_mb):
    """Pass http(s)/data: URLs through; turn a local file into a base64 data URI."""
    if re.match(r"^(https?://|data:)", value, re.IGNORECASE):
        return value
    path = pathlib.Path(value).expanduser()
    if not path.is_file():
        raise ValueError("not a URL and no such file: %s" % value)
    size_mb = path.stat().st_size / (1024.0 * 1024.0)
    if size_mb > max_mb:
        raise ValueError(
            "local video is %.1f MB, over --max-mb %.1f (use a public URL instead)"
            % (size_mb, max_mb)
        )
    mime = VIDEO_MIME.get(path.suffix.lower(), "video/mp4")
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return "data:%s;base64,%s" % (mime, b64)


def build_content(prompt, video, max_mb):
    if not video:
        return prompt
    return [
        {"type": "video_url", "video_url": {"url": video_url(video, max_mb)}},
        {"type": "text", "text": prompt},
    ]


def post_json(url, api_key, payload, timeout):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError("request to %s failed: %s" % (url, exc))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="video-ask",
        description="Send a prompt plus an optional video to a vision model and print the raw JSON reply.",
        epilog="example: video-ask 'summarize this clip' --video https://example.com/a.mp4 --model qwen-vl-max",
    )
    parser.add_argument(
        "prompt", nargs="?", default=DEFAULT_PROMPT,
        help="question about the video (default: %(default)s)",
    )
    parser.add_argument(
        "--video",
        help="http(s) URL, data: URI, or local file path (sent inline as base64)",
    )
    parser.add_argument(
        "--model", default=DEFAULT_MODEL,
        help="model name put in the request body (default: %(default)s)",
    )
    parser.add_argument(
        "--base-url", default=os.environ.get("VIDEO_API_BASE", DEFAULT_BASE),
        help="OpenAI-compatible base URL (default: %(default)s)",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("DASHSCOPE_API_KEY") or os.environ.get("OPENAI_API_KEY"),
        help="API key (default: $DASHSCOPE_API_KEY or $OPENAI_API_KEY)",
    )
    parser.add_argument(
        "--timeout", type=float, default=120.0,
        help="network timeout in seconds (default: %(default)s)",
    )
    parser.add_argument(
        "--max-mb", type=float, default=20.0,
        help="max size of a local video file in MB (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    if not args.api_key:
        print(
            "error: missing API key; set DASHSCOPE_API_KEY (or OPENAI_API_KEY) or pass --api-key",
            file=sys.stderr,
        )
        return 2

    try:
        content = build_content(args.prompt, args.video, args.max_mb)
    except (ValueError, OSError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2

    payload = {"model": args.model, "messages": [{"role": "user", "content": content}]}
    url = args.base_url.rstrip("/") + "/chat/completions"

    try:
        status, body = post_json(url, args.api_key, payload, args.timeout)
    except RuntimeError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1

    if 200 <= status < 300:
        print(body)
        return 0
    print("error: HTTP %s from %s" % (status, url), file=sys.stderr)
    print(body, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
