"""Standalone command line interface for Mobile Office SQLCipher data."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import click

from .reader import MobileOfficeReader, MobileOfficeReadError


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
    data_dir = _config_value("MOBILE_OFFICE_DATA_DIR", r"D:\System\Documents\yidongbangong")
    dll_path = _config_value("MOBILE_OFFICE_SQLCIPHER_DLL", ".")
    keys_file = _config_value("MOBILE_OFFICE_KEYS_FILE")
    secret = _config_value("ARCHIVE_SECRET_KEY")
    if not secret:
        raise MobileOfficeReadError("ARCHIVE_SECRET_KEY is required to identify Mobile Office accounts")
    return MobileOfficeReader(
        os.path.expandvars(data_dir), secret, os.path.expandvars(dll_path),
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
