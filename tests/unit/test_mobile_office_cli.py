from click.testing import CliRunner

from wechat_archive.mobile_office import cli as cli_module
from wechat_archive.mobile_office.cli import cli
from wechat_archive.mobile_office.reader import MobileOfficeAccount


def test_cli_help_lists_standalone_commands() -> None:
    result = CliRunner().invoke(cli, ["--help"])

    assert result.exit_code == 0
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
