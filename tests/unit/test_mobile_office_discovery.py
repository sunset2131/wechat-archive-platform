from wechat_mobile_office_archive.mobile_office import discovery
from wechat_mobile_office_archive.mobile_office.reader import is_x64_pe_dll


def test_state_roundtrip_uses_the_wechat_cli_home(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("WECHAT_CLI_HOME", str(tmp_path / "state"))

    target = discovery.write_state(tmp_path / "data", tmp_path / "e_sqlcipher_x64.dll")

    assert target == tmp_path / "state" / "mobile-office.json"
    assert discovery.read_state() == {
        "data_dir": str(tmp_path / "data"),
        "sqlcipher_dll": str(tmp_path / "e_sqlcipher_x64.dll"),
    }


def test_read_state_tolerates_missing_or_broken_files(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("WECHAT_CLI_HOME", str(tmp_path / "state"))

    assert discovery.read_state() == {}

    target = discovery.state_file()
    target.parent.mkdir(parents=True)
    target.write_text("{not json", encoding="utf-8")

    assert discovery.read_state() == {}


def test_has_accounts_requires_a_sqlite_message_database(tmp_path) -> None:
    assert not discovery.has_accounts(tmp_path)

    sqlite_dir = tmp_path / "13800138000" / "sqlite"
    sqlite_dir.mkdir(parents=True)
    assert not discovery.has_accounts(tmp_path)

    (sqlite_dir / "DataBases_msg.db").write_bytes(b"fixture")
    assert discovery.has_accounts(tmp_path)


def test_package_ships_a_usable_sqlcipher_library() -> None:
    bundled = discovery.bundled_dll()

    assert bundled is not None
    assert bundled.name == "e_sqlcipher_x64.dll"
    assert is_x64_pe_dll(bundled)
