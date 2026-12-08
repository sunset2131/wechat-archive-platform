from wechat_mobile_office_archive.mobile_office.credentials import derive_candidates


def test_eleven_digit_account_yields_two_stable_candidates() -> None:
    first = derive_candidates("13800138000")
    second = derive_candidates("13800138000")

    assert first == second
    assert len(first) == 2
    assert len(set(first)) == 2
    assert all(len(candidate) == 32 for candidate in first)
    assert all(set(candidate) <= set("0123456789abcdef") for candidate in first)


def test_prefixed_identifier_keeps_the_local_number_variant() -> None:
    prefixed = derive_candidates("8613800138000")
    local = derive_candidates("13800138000")

    assert prefixed[0] != local[0]
    assert prefixed[1] == local[0]


def test_directory_without_digits_yields_no_candidates() -> None:
    assert derive_candidates("fixture-account") == []
    assert derive_candidates("") == []
