"""Stable opaque identities for local Mobile Office accounts."""

from __future__ import annotations

import hashlib
import hmac
import re


class IdentityError(ValueError):
    pass


def account_identity(directory_name: str, secret_key: str) -> str:
    digits = "".join(re.findall(r"[0-9]", directory_name))
    if not digits:
        raise IdentityError("account directory does not contain a numeric identity")
    if not secret_key:
        raise IdentityError("ARCHIVE_SECRET_KEY is required to identify Mobile Office accounts")
    payload = b"mobile-office:v1\0" + digits.encode("ascii")
    digest = hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"mobile-office:v1:{digest}"
