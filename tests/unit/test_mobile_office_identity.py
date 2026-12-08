from __future__ import annotations

import hashlib
import hmac

import pytest

from wechat_mobile_office_archive.mobile_office.identity import IdentityError, account_identity


def test_account_identity_is_stable_and_does_not_expose_directory_name() -> None:
    secret = "unit-test-secret"
    identity = account_identity("+86 13800138000", secret)
    expected = hmac.new(
        secret.encode(),
        b"mobile-office:v1\0" + b"8613800138000",
        hashlib.sha256,
    ).hexdigest()

    assert identity == f"mobile-office:v1:{expected}"
    assert "13800138000" not in identity
    assert identity == account_identity("8613800138000", secret)


def test_account_identity_requires_digits_and_secret() -> None:
    with pytest.raises(IdentityError):
        account_identity("account", "secret")
    with pytest.raises(IdentityError):
        account_identity("13800138000", "")
