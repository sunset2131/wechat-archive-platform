"""Standalone command line interface for Mobile Office SQLCipher data."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import click

from .discovery import (
    bundled_dll,
    discover_data_dir,
    has_accounts,
    is_runtime_temp,
    read_state,
    write_state,
)
from .reader import MobileOfficeReader, MobileOfficeReadError, is_x64_pe_dll


def _config_value(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    if value is not None:
        return value
    if getattr(sys, "frozen", False):
        env_path = Path(sys.executable).resolve().parent / ".env"
    else:
        env_path = Path(__file__).resolve().parents[2] / ".env"
    try:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            key, separator, raw = line.partition("=")
            if separator and key.strip() == name:
                return raw.strip().strip("\"'")
    except (OSError, UnicodeError):
        pass
    return default


def _reader() -> MobileOfficeReader:
    state = read_state()
    data_dir = (
        _config_value("MOBILE_OFFICE_DATA_DIR")
        or state.get("data_dir")
        or ""
    )
    if not data_dir:
        discovered = discover_data_dir()
        data_dir = str(discovered) if discovered else ""
    if not data_dir:
        raise MobileOfficeReadError(
            "Mobile Office data directory not found; run `mobile-office-cli init` "
            "or set MOBILE_OFFICE_DATA_DIR"
        )
    dll_path = _config_value("MOBILE_OFFICE_SQLCIPHER_DLL")
    keys_file = _config_value("MOBILE_OFFICE_KEYS_FILE")
    secret = _config_value("ARCHIVE_SECRET_KEY")
    if not secret:
        raise MobileOfficeReadError("ARCHIVE_SECRET_KEY is required to identify Mobile Office accounts")
    return MobileOfficeReader(
        os.path.expandvars(data_dir), secret,
        os.path.expandvars(dll_path) if dll_path else None,
        os.path.expandvars(keys_file) if keys_file else None,
    )


def _emit(value: Any, output_format: str) -> None:
    if output_format == "json":
        click.echo(json.dumps(value, ensure_ascii=False).encode("utf-8"))
        return
    if isinstance(value, list):
        for item in value:
            click.echo("\t".join(str(item.get(key, "")) for key in item))
    else:
        click.echo(json.dumps(value, ensure_ascii=False, indent=2))


@click.group()
def cli() -> None:
    """Read Mobile Office messages from local SQLCipher databases."""


@cli.command("init")
@click.option("--data-dir", "data_dir", default=None, help="移动办公数据根目录（默认自动探测）")
@click.option("--dll", "dll_path", default=None, help="SQLCipher DLL 路径（默认使用随包 DLL）")
@click.option("--force", is_flag=True, help="忽略已保存的状态重新探测")
def init_command(data_dir: str | None, dll_path: str | None, force: bool) -> None:
    """Auto-detect the data directory and DLL, verify accounts, and save state."""

    state = {} if force else read_state()
    root = data_dir or _config_value("MOBILE_OFFICE_DATA_DIR") or state.get("data_dir")
    if root:
        candidate = Path(os.path.expandvars(os.path.expanduser(root)))
        if not has_accounts(candidate):
            raise click.ClickException(f"目录下未找到账号数据：{candidate}")
    else:
        discovered = discover_data_dir()
        if discovered is None:
            raise click.ClickException(
                "未找到移动办公数据目录；请用 --data-dir 指定（根目录下每个账号一个子目录）"
            )
        candidate = discovered

    library = dll_path or _config_value("MOBILE_OFFICE_SQLCIPHER_DLL") or state.get("sqlcipher_dll")
    if library:
        library_path = Path(os.path.expandvars(os.path.expanduser(library)))
        if not library_path.is_file() or not is_x64_pe_dll(library_path):
            raise click.ClickException(f"不是有效的 64 位 SQLCipher DLL：{library_path}")
    else:
        bundled = bundled_dll()
        if bundled is None:
            raise click.ClickException("未找到 SQLCipher DLL；请用 --dll 指定")
        library_path = bundled

    secret = _config_value("ARCHIVE_SECRET_KEY")
    if not secret:
        raise click.ClickException("ARCHIVE_SECRET_KEY 未配置；移动办公账号 ID 依赖该密钥")

    reader = MobileOfficeReader(candidate, secret, library_path)
    accounts = reader.list_accounts()
    if not accounts:
        raise click.ClickException(f"账号目录为空或无法识别：{candidate}")

    readable = 0
    report: list[str] = []
    for account in accounts:
        label = f"{account.account_id[:31]}…"
        try:
            reader.verify(account.account_id)
        except MobileOfficeReadError as exc:
            report.append(f"  [失败] {label}  {exc}")
        else:
            readable += 1
            report.append(f"  [可读] {label}")

    persisted_dll = None if is_runtime_temp(library_path) else library_path.resolve()
    target = write_state(candidate.resolve(), persisted_dll)
    click.echo(f"数据目录：{candidate.resolve()}")
    if persisted_dll is None:
        click.echo("SQLCipher DLL：随包提供（运行期自动解析）")
    else:
        click.echo(f"SQLCipher DLL：{library_path.resolve()}")
    click.echo(f"状态文件：{target}")
    click.echo(f"账号 {len(accounts)} 个，凭据验证通过 {readable} 个")
    for line in report:
        click.echo(line)
    if readable != len(accounts):
        click.echo(
            "部分账号无法用推导凭据打开；如需继续，配置 MOBILE_OFFICE_KEYS_FILE 覆盖。",
            err=True,
        )
        raise click.exceptions.Exit(2)


@cli.command("accounts")
@click.option("--format", "output_format", type=click.Choice(["json", "text"]), default="json")
def accounts_command(output_format: str) -> None:
    """List local accounts using opaque platform identities."""
    try:
        entries = [
            {"account_id": account.account_id, "display_name": account.display_name}
            for account in _reader().list_accounts()
        ]
    except MobileOfficeReadError as exc:
        click.echo(str(exc), err=True)
        raise click.exceptions.Exit(2) from None
    _emit(entries, output_format)


@cli.command("sessions")
@click.option("--account", "account_id", required=True)
@click.option("--format", "output_format", type=click.Choice(["json", "text"]), default="json")
def sessions_command(account_id: str, output_format: str) -> None:
    """List groups for the explicitly selected account."""
    try:
        groups = _reader().list_groups(account_id)
    except MobileOfficeReadError as exc:
        click.echo(str(exc), err=True)
        raise click.exceptions.Exit(2) from None
    _emit(
        [
            {
                "group_id": group.group_id,
                "display_name": group.display_name,
                "has_local_messages": group.has_local_messages,
            }
            for group in groups
        ],
        output_format,
    )


@cli.command("history")
@click.option("--account", "account_id", required=True)
@click.option("--group", "group_id", required=True)
@click.option("--after-local-id", type=click.IntRange(min=0), default=0)
@click.option("--limit", type=click.IntRange(min=1, max=500), default=100)
@click.option("--format", "output_format", type=click.Choice(["json", "text"]), default="json")
def history_command(
    account_id: str,
    group_id: str,
    after_local_id: int,
    limit: int,
    output_format: str,
) -> None:
    """Read a page of messages from one group."""
    try:
        page = _reader().read_messages(account_id, group_id, after_local_id, limit)
    except MobileOfficeReadError as exc:
        click.echo(str(exc), err=True)
        raise click.exceptions.Exit(2) from None
    _emit(
        {
            "items": [
                {
                    "local_id": item.local_id,
                    "external_id": item.external_id,
                    "timestamp_ms": item.timestamp_ms,
                    "sender_id": item.sender_id,
                    "sender_name": item.sender_name,
                    "is_self": item.is_self,
                    "content_type": item.content_type,
                    "base_type": item.base_type,
                    "msg_type": item.msg_type,
                    "content_text": item.content_text,
                    "content_json": item.content_json,
                    "content_raw": item.content_raw,
                    "content_raw_encoding": item.content_raw_encoding,
                }
                for item in page.items
            ],
            "has_more": page.has_more,
            "next_after_local_id": page.next_after_local_id,
            "scanned": page.scanned,
            "warnings": [],
        },
        output_format,
    )


if __name__ == "__main__":
    cli()
