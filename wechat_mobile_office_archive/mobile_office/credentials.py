"""Derive Mobile Office SQLCipher credentials from the account directory name.

The client stores no credential file. Its local databases are keyed by a value
derived from the account directory name (the account phone number). The same
derivation is used by the reference reader in the China Mobile reading system,
and it was verified against a live 2.3.2000 client on the target Windows host.

A credential returned here has to be proven by actually opening a database;
callers must not persist it. ``MOBILE_OFFICE_KEYS_FILE`` remains the override
for hosts where a different, externally issued credential applies.
"""

from __future__ import annotations

import hashlib
import re

_SQRT_HALF = 0.5 ** 0.5


def _fixed4(value: float) -> str:
    """Format like the reference implementation's ``toFixed(4)`` step."""

    return "%.4f" % value


def _identifier_variants(directory_name: str) -> list[str]:
    name = (directory_name or "").strip()
    variants: list[str] = []
    if name:
        variants.append(name)
    digits = re.sub(r"\D", "", name)
    if digits and digits != name and digits not in variants:
        variants.append(digits)
    if digits.startswith("86") and len(digits) == 13:
        local = digits[2:]
        if local not in variants:
            variants.append(local)
    elif len(digits) == 11:
        prefixed = "86" + digits
        if prefixed not in variants:
            variants.append(prefixed)
    return variants


def derive_candidates(directory_name: str) -> list[str]:
    """Return candidate credentials for an account directory, most likely first."""

    candidates: list[str] = []
    for variant in _identifier_variants(directory_name):
        try:
            seed = _fixed4(float(variant) * _SQRT_HALF)
        except ValueError:
            continue
        digest = hashlib.md5(seed.encode("utf-8")).hexdigest()
        if digest not in candidates:
            candidates.append(digest)
    return candidates
