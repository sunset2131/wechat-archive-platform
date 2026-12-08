"""Discover configured WeChat accounts and keep account rows in sync."""

from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..archive.service import discover_account_paths
from ..config import get_settings
from ..db.models import Account
from ..logging import get_logger
from ..mobile_office.reader import MobileOfficeReadError
from .mobile_office_accounts import reader_for_platform

logger = get_logger(__name__)


def sync_account_rows(db: Session) -> list[Account]:
    accounts: list[Account] = []
    for paths in discover_account_paths():
        account = db.scalar(
            select(Account).where(
                Account.source_type == "wechat",
                Account.source_identity == f"wechat:{paths.wxid}",
            )
        )
        if account is None:
            account = Account(
                wxid=paths.wxid,
                source_type="wechat",
                source_identity=f"wechat:{paths.wxid}",
                display_name=paths.wxid,
                db_dir=str(paths.db_dir),
                enabled=True,
            )
            db.add(account)
            db.flush()
        else:
            account.db_dir = str(paths.db_dir)
        accounts.append(account)

    accounts.extend(sync_mobile_office_account_rows(db))
    return accounts


def sync_mobile_office_account_rows(db: Session) -> list[Account]:
    settings = get_settings()
    accounts: list[Account] = []
    try:
        if settings.mobile_office_sqlcipher_dll is None or settings.mobile_office_keys_file is None:
            return accounts
        reader = reader_for_platform()
        for local_account in reader.list_accounts():
            db.execute(
                insert(Account)
                .values(
                    wxid=local_account.account_id,
                    source_type="mobile_office",
                    source_identity=local_account.account_id,
                    display_name=local_account.display_name,
                    db_dir=None,
                    enabled=True,
                )
                .on_conflict_do_nothing(
                    index_elements=["source_type", "source_identity"],
                    index_where=text("source_identity <> ''"),
                )
            )
            account = db.scalar(
                select(Account).where(
                    Account.source_type == "mobile_office",
                    Account.source_identity == local_account.account_id,
                )
            )
            if account is None:
                continue
            accounts.append(account)
    except (MobileOfficeReadError, OSError) as exc:
        logger.info("Mobile Office account discovery unavailable (%s)", type(exc).__name__)
    return accounts
