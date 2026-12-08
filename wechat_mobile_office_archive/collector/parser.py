"""Parse WeChat message payloads into a small, sanitized JSON shape."""

from __future__ import annotations

import base64
import binascii
import json
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from xml.etree.ElementTree import Element

from wechat_cli.core.messages import (
    _collapse_text,
    _parse_int,
    _parse_xml_root,
    _split_msg_type,
)

_TAG_RE = re.compile(r"<[^>]+>")
_URL_RE = re.compile(r"(?:https?://|//)[^\s<>\"']+", re.IGNORECASE)
_QUOTE_SENDER_PREFIX_RE = re.compile(r"^wxid_[a-zA-Z0-9_-]+:\s*")
_ENCODED_OBJECT_RE = re.compile(r"eyJ[a-zA-Z0-9+/_-]{61,}={0,2}")
_QUOTE_MEDIA_LABELS = {3: "[图片]", 34: "[语音]", 43: "[视频]", 47: "[表情]"}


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


def _is_encoded_object(value: str) -> bool:
    if not _ENCODED_OBJECT_RE.fullmatch(value):
        return False
    try:
        decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
        return isinstance(json.loads(decoded), dict)
    except (binascii.Error, ValueError, RecursionError):
        return False


def _quote_preview(refer: Element) -> str:
    reference_type, _ = _split_msg_type(refer.findtext("type"))
    media_label = _QUOTE_MEDIA_LABELS.get(reference_type)
    if media_label:
        return media_label

    content = refer.find("content")
    if content is None:
        return ""
    value = (content.text or "").strip()
    sender_prefix = _QUOTE_SENDER_PREFIX_RE.match(value)
    payload = value[sender_prefix.end():] if sender_prefix else value
    if len(content) or (payload.startswith("<") and _parse_xml_root(payload) is not None):
        return "[引用内容不可预览]"
    if (reference_type != 1 or sender_prefix) and _is_encoded_object(payload):
        return "[引用内容不可预览]"
    return _text(value)


def format_quote_text(content_json: dict[str, Any]) -> str:
    body = content_json.get("title") or "[引用消息]"
    quote = content_json.get("quote", {})
    preview = quote.get("content")
    if not preview:
        return body
    name = quote.get("display_name")
    attribution = f" {name}" if name else ""
    return f"{body}\n  ↳ 回复{attribution}: {preview}"


def _appmsg(content: str, sub_type: int) -> dict[str, Any]:
    root = _parse_xml_root(content)
    if root is None:
        return {}
    appmsg = root if root.tag == "appmsg" else root.find(".//appmsg")
    if appmsg is None:
        return {}
    appmsg_type = _parse_int(appmsg.findtext("type")) or sub_type
    raw_title = appmsg.findtext("title")
    title = redact_urls(_collapse_text(raw_title)) if appmsg_type == 57 else _text(raw_title)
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
            "content": _quote_preview(refer) if appmsg_type == 57 else _text(refer.findtext("content")),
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
        result = _appmsg(content, sub_type)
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
