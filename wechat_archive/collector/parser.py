"""Parse WeChat message payloads into a small, sanitized JSON shape."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from wechat_cli.core.messages import (
    _collapse_text,
    _parse_int,
    _parse_xml_root,
    _split_msg_type,
)

_TAG_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"(?:https?://|//)[^\s<>\"']+", re.IGNORECASE)


def _safe_url(value: str) -> str:
    """Keep only http(s) scheme, host and path; drop query/fragment/userinfo."""
    try:
        parts = urlsplit(value)
        if parts.scheme.lower() not in ("http", "https"):
            return ""
        netloc = parts.netloc.rsplit("@", 1)[-1]
        return urlunsplit((parts.scheme.lower(), netloc, parts.path, "", ""))[:1000]
    except Exception:
        return ""


def redact_urls(text: str) -> str:
    if not text:
        return text
    return _URL_RE.sub(lambda match: _safe_url(match.group(0)) or "[链接]", text)


def _text(value: str | None, limit: int = 300) -> str:
    if not value:
        return ""
    cleaned = _collapse_text(_TAG_RE.sub("", value))
    cleaned = redact_urls(cleaned)
    return cleaned[:limit] + ("..." if len(cleaned) > limit else "")


def _appmsg(content: str) -> dict[str, Any]:
    root = _parse_xml_root(content)
    if root is None:
        return {}
    appmsg = root.find(".//appmsg")
    if appmsg is None:
        return {}
    appmsg_type = _parse_int((appmsg.findtext("type") or "").strip(), 0)
    title = _text(appmsg.findtext("title"))
    result: dict[str, Any] = {"appmsg_type": appmsg_type, "title": title}
    if appmsg_type == 6 and title:
        result["filename"] = title
    url = _safe_url((appmsg.findtext("url") or "").strip())
    if url:
        result["url"] = url
    des = _text(appmsg.findtext("des"))
    if des:
        result["description"] = des

    attach = appmsg.find(".//appattach")
    if attach is not None:
        size = _parse_int((attach.findtext("totallen") or "").strip(), 0)
        ext = (attach.findtext("fileext") or "").strip()
        if size:
            result["file_size"] = size
        if re.fullmatch(r"[A-Za-z0-9]{1,16}", ext):
            result["file_ext"] = ext

    refer = appmsg.find(".//refermsg")
    if refer is not None:
        quote = {
            "display_name": _text(refer.findtext("displayname"), 100),
            "content": _text(refer.findtext("content"), 300),
        }
        if quote["display_name"] or quote["content"]:
            result["quote"] = quote

    return result


def _location(content: str) -> dict[str, Any]:
    root = _parse_xml_root(content)
    if root is None:
        return {}
    loc = root.find(".//location")
    if loc is None:
        return {}
    result: dict[str, Any] = {}
    for key, source in (
        ("lat", "x"),
        ("lng", "y"),
        ("label", "label"),
        ("poi", "poiname"),
        ("scale", "scale"),
    ):
        value = (loc.get(source) or "").strip()
        if value:
            result[key] = redact_urls(value)[:255]
    return result


def _voip(content: str) -> dict[str, Any]:
    root = _parse_xml_root(content)
    if root is None:
        return {"voip_status": "[通话]"}
    msg = _text(root.findtext(".//VoIPBubbleMsg/msg"), 100)
    duration = _text(root.findtext(".//VoIPBubbleMsg/duration"), 32)
    result: dict[str, Any] = {}
    if msg:
        result["voip_status"] = msg
    if duration:
        result["duration"] = duration
    return result


def _media(content: str, base_type: int) -> dict[str, Any]:
    root = _parse_xml_root(content)
    if root is None:
        return {}
    if base_type == 3:
        node = root.find(".//img")
        kind = "image"
    elif base_type == 43:
        node = root.find(".//videomsg")
        kind = "video"
    else:
        node = root.find(".//voicemsg")
        kind = "voice"
    if node is None:
        return {"media_type": kind}

    result: dict[str, Any] = {"media_type": kind}
    for key, attr in (
        ("width", "cdnthumbwidth"),
        ("height", "cdnthumbheight"),
        ("duration", "playlength"),
        ("voice_length", "voicelength"),
        ("file_size", "length"),
        ("md5", "md5"),
    ):
        value = (node.get(attr) or "").strip()
        if value:
            result[key] = value[:64]
    return result


def _system(content: str) -> dict[str, Any]:
    root = _parse_xml_root(content)
    if root is None:
        return {}
    result: dict[str, Any] = {}
    sys_type = (root.get("type") or "").strip()
    if sys_type:
        result["system_type"] = sys_type[:64]
    text = _text(root.findtext(".//revokemsg/content"), 200)
    if text:
        result["text"] = text
    return result


def parse_content_json(content: str | None, local_type: int) -> dict[str, Any]:
    """Return a JSON-safe, sanitized view of a message payload."""
    if not content:
        return {}
    base_type, sub_type = _split_msg_type(local_type)
    result: dict[str, Any] = {}
    if base_type == 49:
        result = _appmsg(content)
    elif base_type == 48:
        result = _location(content)
    elif base_type == 50:
        result = _voip(content)
    elif base_type in (3, 34, 43):
        result = _media(content, base_type)
    elif base_type in (10000, 10002):
        result = _system(content)
    if sub_type and base_type == 49:
        result.setdefault("appmsg_type", sub_type)
    return result
