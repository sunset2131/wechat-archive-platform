from click.testing import CliRunner

from wechat_mobile_office_archive.mobile_office import cli as cli_module
from wechat_mobile_office_archive.mobile_office.cli import cli
from wechat_mobile_office_archive.mobile_office.reader import MobileOfficeAccount, MobileOfficeReadError


def test_cli_help_lists_standalone_commands() -> None:
    result = CliRunner().invoke(cli, ["--help"])

    assert result.exit_code == 0
    assert "init" in result.output
    assert "accounts" in result.output
    assert "sessions" in result.output
    assert "history" in result.output


def test_history_requires_account_and_group() -> None:
    result = CliRunner().invoke(cli, ["history"])

    assert result.exit_code == 2
    assert "--account" in result.output


def test_accounts_errors_without_secret(monkeypatch) -> None:
    monkeypatch.delenv("ARCHIVE_SECRET_KEY", raising=False)
    monkeypatch.setattr(cli_module, "_config_value", lambda name, default="": "" if name == "ARCHIVE_SECRET_KEY" else default)
    result = CliRunner().invoke(cli, ["accounts"])

    assert result.exit_code == 2
    assert "ARCHIVE_SECRET_KEY" in result.output
    assert "13800138000" not in result.output


def test_json_output_is_utf8_even_with_legacy_terminal_encoding(monkeypatch, tmp_path) -> None:
    class Reader:
        def list_accounts(self):
            return [MobileOfficeAccount("fixture", "移动办公", tmp_path)]

    monkeypatch.setattr(cli_module, "_reader", Reader)
    result = CliRunner(charset="cp936").invoke(cli, ["accounts"])

    assert result.exit_code == 0
    assert "移动办公".encode() in result.stdout_bytes


def test_init_detects_paths_and_verifies_accounts(tmp_path, monkeypatch) -> None:
    from wechat_mobile_office_archive.mobile_office import discovery

    data = tmp_path / "data"
    (data / "13800138000" / "sqlite").mkdir(parents=True)
    (data / "13800138000" / "sqlite" / "DataBases_msg.db").write_bytes(b"fixture")
    monkeypatch.setenv("WECHAT_CLI_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(cli_module, "discover_data_dir", lambda: data)
    monkeypatch.setattr(cli_module, "bundled_dll", discovery.bundled_dll)
    monkeypatch.setattr(
        cli_module,
        "_config_value",
        lambda name, default="": "fixture-secret" if name == "ARCHIVE_SECRET_KEY" else default,
    )

    class Reader:
        def __init__(self, *args, **kwargs) -> None:
            self.args = args

        def list_accounts(self):
            return [MobileOfficeAccount("mobile-office:v1:fixture", "移动办公账号", data)]

        def verify(self, account_id):
            return None

    monkeypatch.setattr(cli_module, "MobileOfficeReader", Reader)
    result = CliRunner().invoke(cli, ["init"])

    assert result.exit_code == 0, result.output
    assert "可读" in result.output
    assert "fixture-secret" not in result.output
    assert discovery.read_state()["data_dir"] == str(data.resolve())
    assert discovery.read_state()["sqlcipher_dll"].endswith("e_sqlcipher_x64.dll")


def test_init_reports_accounts_that_cannot_be_opened(tmp_path, monkeypatch) -> None:
    from wechat_mobile_office_archive.mobile_office import discovery

    data = tmp_path / "data"
    (data / "13800138000" / "sqlite").mkdir(parents=True)
    (data / "13800138000" / "sqlite" / "DataBases_msg.db").write_bytes(b"fixture")
    monkeypatch.setenv("WECHAT_CLI_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(cli_module, "discover_data_dir", lambda: data)
    monkeypatch.setattr(cli_module, "bundled_dll", discovery.bundled_dll)
    monkeypatch.setattr(
        cli_module,
        "_config_value",
        lambda name, default="": "fixture-secret" if name == "ARCHIVE_SECRET_KEY" else default,
    )

    class Reader:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def list_accounts(self):
            return [MobileOfficeAccount("mobile-office:v1:fixture", "移动办公账号", data)]

        def verify(self, account_id):
            raise MobileOfficeReadError("No SQLCipher credential could open this account")

    monkeypatch.setattr(cli_module, "MobileOfficeReader", Reader)
    result = CliRunner().invoke(cli, ["init"])

    assert result.exit_code == 2
    assert "MOBILE_OFFICE_KEYS_FILE" in result.output
