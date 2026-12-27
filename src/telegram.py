#!/usr/bin/env python3
"""Telegram Bot API helper using Muse's stored credential surrogate."""
import argparse
import json
import mimetypes
import os
import sys
import uuid
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import read_json_response, url_with_surrogate_path_segment

ALLOWED_HOSTS = ["api.telegram.org"]
CREDENTIAL = os.environ.get("TELEGRAM_CREDENTIAL", "custom.telegram")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, payload=None):
    url = url_with_surrogate_path_segment(
        f"https://api.telegram.org/bot{{}}/{method}",
        CREDENTIAL,
        allowed_hosts=ALLOWED_HOSTS,
    )
    # Telegram returns 404 when the surrogate marker colon stays percent-encoded.
    url = url.replace("hsurr%3A", "hsurr:")
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=35) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return {"ok": False, "error_code": exc.code, "description": body[:500]}


def download_file(file_id, output_path):
    """Download a Telegram file (video/document/photo) via getFile.

    Bot API downloads are limited to 20 MB. The file path returned by
    Telegram is validated before use, and the credential surrogate is
    placed in the URL path the same way as for API calls.
    """
    info = call("getFile", {"file_id": file_id})
    if not info.get("ok"):
        return info
    file_path = info.get("result", {}).get("file_path", "")
    if not file_path or ".." in file_path.split("/") or file_path.startswith("/"):
        return {"ok": False, "description": f"unsafe file_path from Telegram: {file_path!r}"}
    url = url_with_surrogate_path_segment(
        f"https://api.telegram.org/file/bot{{}}/{file_path}",
        CREDENTIAL,
        allowed_hosts=ALLOWED_HOSTS,
    )
    url = url.replace("hsurr%3A", "hsurr:")
    request = urllib.request.Request(url)
    parent = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(parent, exist_ok=True)
    total = 0
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=120) as response, \
                open(output_path, "wb") as out:
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                total += len(chunk)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error_code": exc.code,
                "description": exc.read().decode("utf-8", errors="replace")[:500]}
    return {"ok": True, "result": {"output_path": output_path, "bytes": total,
                                   "file_path": file_path,
                                   "file_size": info["result"].get("file_size")}}


SEND_MEDIA = {
    # command -> (Bot API method, form field name)
    "send-photo": ("sendPhoto", "photo"),
    "send-video": ("sendVideo", "video"),
    "send-document": ("sendDocument", "document"),
    "send-voice": ("sendVoice", "voice"),
    "send-audio": ("sendAudio", "audio"),
    "send-animation": ("sendAnimation", "animation"),
}


def send_media(command, chat_id, file_path, caption=None, reply_to=None):
    """Upload a local file to Telegram as photo/video/document/voice/audio.

    Bot API uploads are limited to 50 MB.
    """
    method, field = SEND_MEDIA[command]
    if not os.path.isfile(file_path):
        return {"ok": False, "description": f"file not found: {file_path}"}
    size = os.path.getsize(file_path)
    if size > 50 * 1024 * 1024:
        return {"ok": False, "description": f"file is {size} bytes; Bot API upload limit is 50 MB"}
    url = url_with_surrogate_path_segment(
        f"https://api.telegram.org/bot{{}}/{method}",
        CREDENTIAL,
        allowed_hosts=ALLOWED_HOSTS,
    )
    url = url.replace("hsurr%3A", "hsurr:")
    boundary = f"----muse{uuid.uuid4().hex}"
    filename = os.path.basename(file_path).replace('"', "_")
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    parts = []

    def add_field(name, value):
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )

    add_field("chat_id", str(chat_id))
    if caption:
        add_field("caption", caption[:1024])
    if reply_to:
        add_field("reply_parameters", json.dumps({"message_id": reply_to}))
    parts.append(
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
            f"filename=\"{filename}\"\r\nContent-Type: {content_type}\r\n\r\n"
        ).encode()
    )
    with open(file_path, "rb") as fh:
        parts.append(fh.read())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    data = b"".join(parts)
    request = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=180) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return {"ok": False, "error_code": exc.code, "description": body[:500]}


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("get-me")
    sub.add_parser("get-webhook-info")

    updates = sub.add_parser("get-updates")
    updates.add_argument("--offset", type=int)
    updates.add_argument("--timeout", type=int, default=0)
    updates.add_argument("--limit", type=int, default=100)

    send = sub.add_parser("send-message")
    send.add_argument("--chat-id", required=True)
    send.add_argument("--reply-to-message-id", type=int)
    # Message text is read from stdin to avoid shell quoting issues.

    download = sub.add_parser("download-file")
    download.add_argument("--file-id", required=True)
    download.add_argument("--output", required=True)

    for name in SEND_MEDIA:
        media = sub.add_parser(name)
        media.add_argument("--chat-id", required=True)
        media.add_argument("--file", required=True)
        media.add_argument("--caption")
        media.add_argument("--reply-to-message-id", type=int)

    args = parser.parse_args()

    if args.command == "get-me":
        result = call("getMe")
    elif args.command == "get-webhook-info":
        result = call("getWebhookInfo")
    elif args.command == "get-updates":
        payload = {"timeout": args.timeout, "limit": args.limit, "allowed_updates": ["message"]}
        if args.offset is not None:
            payload["offset"] = args.offset
        result = call("getUpdates", payload)
    elif args.command == "send-message":
        text = sys.stdin.read()
        if not text.strip():
            raise SystemExit("message text on stdin is empty")
        payload = {"chat_id": args.chat_id, "text": text}
        if args.reply_to_message_id:
            payload["reply_parameters"] = {"message_id": args.reply_to_message_id}
        result = call("sendMessage", payload)
    elif args.command == "download-file":
        result = download_file(args.file_id, args.output)
    elif args.command in SEND_MEDIA:
        result = send_media(args.command, args.chat_id, args.file,
                            caption=args.caption, reply_to=args.reply_to_message_id)
    else:
        raise SystemExit(f"unknown command {args.command}")

    print(json.dumps(result, ensure_ascii=False))
    if not result.get("ok"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
