"""Discover configured WeChat accounts and keep account rows in sync."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..archive.service import discover_account_paths
from ..db.models import Account
from ..logging import get_logger

logger = get_logger(__name__)


def sync_account_rows(db: Session) -> list[Account]:
    accounts: list[Account] = []
    for paths in discover_account_paths():
        account = db.scalar(select(Account).where(Account.wxid == paths.wxid))
        if account is None:
            account = Account(
                wxid=paths.wxid,
                display_name=paths.wxid,
                db_dir=str(paths.db_dir),
                enabled=True,
            )
            db.add(account)
            db.flush()
        else:
            account.db_dir = str(paths.db_dir)
        accounts.append(account)
    return accounts
