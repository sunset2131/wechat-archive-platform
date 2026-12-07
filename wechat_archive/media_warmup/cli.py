"""Local CLI for the image warm-up workflow.

Phase 0 only: plan, sweep and guided watch. Nothing here clicks WeChat; the
experimental UI driver is intentionally not wired into this command yet.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from sqlalchemy import select

from ..db.models import Account, MediaBackfill
from ..db.session import advisory_session, session_scope
from ..logging import get_logger, setup_logging
from ..config import get_settings
import hashlib

from .plan import WarmupTarget, build_plan, filter_targets
from .sweep import mark_expired, sweep_missing
from .viewer import WindowsViewerWalker, walk_viewer
from .harvest import learn_xor_key, remember_xor_key

logger = get_logger(__name__)

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_BUSY = 3


def _write_summary(payload: dict[str, object]) -> None:
    """Append one line of audit data; never includes chat text or image bytes."""
    home = get_settings().wechat_cli_home
    try:
        home.mkdir(parents=True, exist_ok=True)
        path = home / "warmup-runs.jsonl"
        record = {"at": datetime.now(timezone.utc).isoformat(), **payload}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        logger.debug("无法写入补采运行摘要", exc_info=False)


def _load_targets(args: argparse.Namespace) -> list[WarmupTarget]:
    with session_scope() as db:
        plan = build_plan(
            db,
            channel_id=args.channel,
            conversation_username=args.conversation,
            month=args.month,
        )
    targets = plan.targets
    if args.account:
        targets = [target for target in targets if target.account_wxid == args.account]
    return targets


def _resolve_account(targets: list[WarmupTarget], requested: str | None) -> str:
    accounts = sorted({target.account_wxid for target in targets})
    if requested:
        if requested not in accounts:
            raise SystemExit(f"账号 {requested} 没有待补采图片；可选：{', '.join(accounts) or '无'}")
        return requested
    if len(accounts) == 1:
        return accounts[0]
    raise SystemExit(
        "检测到多个微信账号，请用 --account 指定：" + (", ".join(accounts) or "无")
    )


def _active_backfill() -> int | None:
    with session_scope() as db:
        return db.scalar(
            select(MediaBackfill.id)
            .where(MediaBackfill.status.in_(("pending", "running")))
            .order_by(MediaBackfill.id)
            .limit(1)
        )


def _print_plan(targets: Iterable[WarmupTarget], *, as_json: bool) -> None:
    from .plan import WarmupPlan

    plan = WarmupPlan(list(targets))
    if as_json:
        print(json.dumps({"total": len(plan.targets), "groups": plan.summary()}, ensure_ascii=False, indent=2))
        return
    print(f"待补采图片：{len(plan.targets)} 张")
    for row in plan.summary():
        print(
            f"  {row['conversation']} ({row['username']}) {row['month']}  "
            f"{row['count']} 张  {row['earliest'][:10]} → {row['latest'][:10]}"
        )


def _account_row(db, wxid: str) -> Account:
    account = db.scalar(select(Account).where(Account.wxid == wxid))
    if account is None:
        raise SystemExit(f"找不到账号 {wxid}")
    return account


def _ensure_xor_key(db, account, config_path) -> int | None:
    from ..collector.media import _image_key_config

    configured = _image_key_config(config_path).get("xor_key")
    if not isinstance(configured, int) or not 0 <= configured <= 255:
        configured = None
    learned = learn_xor_key(db, account)
    if learned is not None:
        if config_path is not None and learned != configured:
            remember_xor_key(config_path, learned)
        return learned
    return configured


def _run_sweep(args: argparse.Namespace, targets: list[WarmupTarget], wxid: str) -> int:
    active = _active_backfill()
    if active is not None and args.apply:
        print(f"已有回填任务 #{active} 在运行，先暂停/结束后再补采", file=sys.stderr)
        return EXIT_BUSY
    with advisory_session(f"wechat-image-warmup:{wxid}") as db:
        if args.apply:
            account = _account_row(db, wxid)
            from ..archive.media import _account_config_path

            xor_key = _ensure_xor_key(db, account, _account_config_path(account))
            remaining = [target for target in targets if target.account_wxid == wxid]
            result = sweep_missing(
                db,
                account,
                remaining,
                apply=True,
                max_files=args.max_files,
                max_file_bytes=args.max_file_bytes,
                xor_key=xor_key,
            )
            print(
                f"扫描 {result.scanned_files} 个文件，解码 {result.decoded_files}，"
                f"补回 {len(result.matched)} 张，跳过超大 {result.skipped_large}"
            )
            if result.matched:
                print("已写入归档：" + ", ".join(digest[:8] for digest in result.matched))
            _write_summary(
                {
                    "mode": "sweep",
                    "account": wxid,
                    "scanned": result.scanned_files,
                    "decoded": result.decoded_files,
                    "matched": len(result.matched),
                    "skipped_large": result.skipped_large,
                }
            )
        else:
            account = _account_row(db, wxid)
            remaining = [target for target in targets if target.account_wxid == wxid]
            result = sweep_missing(
                db,
                account,
                remaining,
                apply=False,
                max_files=args.max_files,
                max_file_bytes=args.max_file_bytes,
            )
            print(
                f"[dry-run] 扫描 {result.scanned_files} 个文件，解码 {result.decoded_files}，"
                f"可补回 {len(result.matched)} 张"
            )
            for digest in result.matched[:20]:
                print(f"  {digest}")
    return EXIT_OK


def _run_guided(args: argparse.Namespace, targets: list[WarmupTarget], wxid: str) -> int:
    if args.apply:
        active = _active_backfill()
        if active is not None:
            print(f"已有回填任务 #{active} 在运行，先暂停/结束后再补采", file=sys.stderr)
            return EXIT_BUSY
    deadline = time.monotonic() + args.minutes * 60
    remaining = [target for target in targets if target.account_wxid == wxid]
    if not remaining:
        print("没有待补采图片")
        return EXIT_OK
    print(f"引导模式：还缺 {len(remaining)} 张。请在微信里打开对应会话的图片；本进程每 {args.interval}s 检查一次。")
    print("提示：Ctrl+C 停止。已读状态、窗口操作都不会被本工具改动。")
    total_matched = 0
    with advisory_session(f"wechat-image-warmup:{wxid}") as db:
        account = _account_row(db, wxid)
        from ..archive.media import _account_config_path

        xor_key = (
            _ensure_xor_key(db, account, _account_config_path(account))
            if args.apply
            else None
        )
        while remaining and time.monotonic() < deadline:
            result = sweep_missing(
                db,
                account,
                remaining,
                apply=bool(args.apply),
                max_files=args.max_files,
                max_file_bytes=args.max_file_bytes,
                xor_key=xor_key,
            )
            if result.matched:
                done = set(result.matched)
                total_matched += len(done)
                if args.apply:
                    remaining = [target for target in remaining if target.md5 not in done]
                print(f"本轮{'补回' if args.apply else '可补回'} {len(done)} 张，剩余 {len(remaining)} 张")
            time.sleep(max(2.0, args.interval))
    _write_summary(
        {
            "mode": "guided",
            "account": wxid,
            "remaining": len(remaining),
            "matched": total_matched,
        }
    )
    if remaining:
        print(f"超时结束，仍有 {len(remaining)} 张未找到")
        return EXIT_OK
    print("全部补齐")
    return EXIT_OK


def _run_walk(args: argparse.Namespace, targets: list[WarmupTarget], wxid: str) -> int:
    """Walk an already-open image viewer with the arrow keys and ingest what lands."""
    if not args.apply:
        print("walk 会驱动查看器并写入归档，请显式加 --apply（可先 plan 查看清单）", file=sys.stderr)
        return EXIT_USAGE
    active = _active_backfill()
    if active is not None:
        print(f"已有回填任务 #{active} 在运行，先暂停/结束后再补采", file=sys.stderr)
        return EXIT_BUSY
    remaining = [target for target in targets if target.account_wxid == wxid]
    if not remaining:
        print("没有待补采图片")
        return EXIT_OK
    started_at = time.time() - 3600
    print(f"准备走查：还缺 {len(remaining)} 张。请保持微信图片查看器在前台；Ctrl+C 停止。")
    harvested_total: list[str] = []
    with advisory_session(f"wechat-image-warmup:{wxid}") as db:
        account = _account_row(db, wxid)
        from ..archive.media import _account_config_path

        xor_key = _ensure_xor_key(db, account, _account_config_path(account))

        talker_hash = None
        if args.conversation:
            talker_hash = hashlib.md5(args.conversation.encode("utf-8")).hexdigest()

        def harvest() -> list[str]:
            nonlocal remaining
            result = sweep_missing(
                db,
                account,
                remaining,
                apply=True,
                max_files=args.max_files,
                max_file_bytes=args.max_file_bytes,
                since=started_at,
                talker_hash=talker_hash,
                xor_key=xor_key,
            )
            done = set(result.matched)
            if done:
                remaining = [target for target in remaining if target.md5 not in done]
                harvested_total.extend(sorted(done))
                print(f"入库 {len(done)} 张，剩余 {len(remaining)} 张")
            return list(done)

        walk_result = walk_viewer(
            remaining,
            WindowsViewerWalker(),
            harvest,
            max_steps=args.steps,
            max_minutes=args.minutes,
            step_seconds=args.step_seconds,
            harvest_every=args.harvest_every,
            no_progress_seconds=args.no_progress_seconds,
            close_on_exit=not args.keep_open,
        )
        if remaining:
            sweep_missing(
                db,
                account,
                remaining,
                apply=True,
                max_files=args.max_files,
                max_file_bytes=args.max_file_bytes,
                talker_hash=talker_hash,
                xor_key=xor_key,
            )
    _write_summary(
        {
            "mode": "walk",
            "account": wxid,
            "steps": walk_result.steps,
            "harvested": len(harvested_total),
            "remaining": len(remaining),
            "stop_reason": walk_result.stop_reason,
            "duration_seconds": walk_result.duration_seconds,
        }
    )
    print(
        f"走查结束：原因={walk_result.stop_reason} 步数={walk_result.steps} "
        f"补回={len(harvested_total)} 剩余={len(remaining)}"
    )
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m wechat_archive.media_warmup",
        description="本机图片补采：清单、全量扫描与引导模式（不操作微信界面）",
    )
    parser.add_argument("--log-level", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--account", help="微信账号 wxid（多账号时必填）")
    common.add_argument("--conversation", help="会话 username")
    common.add_argument("--month", help="限定月份 YYYY-MM")
    common.add_argument("--channel", type=int, help="限定通道 ID")
    common.add_argument("--json", action="store_true", help="JSON 输出（仅 plan）")

    plan = sub.add_parser("plan", parents=[common], help="列出仍缺的图片")
    plan.set_defaults(func="plan")

    sweep = sub.add_parser("sweep", parents=[common], help="全量解码本机文件并按 MD5 补回")
    sweep.add_argument("--apply", action="store_true", help="真正写入归档（默认 dry-run）")
    sweep.add_argument("--max-files", type=int, default=None)
    sweep.add_argument("--max-file-bytes", type=int, default=64 * 1024 * 1024)
    sweep.set_defaults(func="sweep")

    guided = sub.add_parser("guided", parents=[common], help="轮询本机文件，边看边补")
    guided.add_argument("--apply", action="store_true", help="真正写入归档（默认 dry-run）")
    guided.add_argument("--interval", type=float, default=5.0)
    guided.add_argument("--minutes", type=float, default=30.0)
    guided.add_argument("--max-files", type=int, default=None)
    guided.add_argument("--max-file-bytes", type=int, default=64 * 1024 * 1024)
    guided.set_defaults(func="guided")

    walk = sub.add_parser(
        "walk",
        parents=[common],
        help="用方向键走查已打开的微信图片查看器（需先手动打开查看器）",
    )
    walk.add_argument("--apply", action="store_true", help="必须显式指定，才会入库")
    walk.add_argument("--steps", type=int, default=3000)
    walk.add_argument("--minutes", type=float, default=45.0)
    walk.add_argument("--step-seconds", type=float, default=0.45)
    walk.add_argument("--harvest-every", type=int, default=40)
    walk.add_argument("--max-files", type=int, default=None)
    walk.add_argument("--max-file-bytes", type=int, default=64 * 1024 * 1024)
    walk.add_argument("--keep-open", action="store_true", help="结束时保留查看器")
    walk.add_argument("--no-progress-seconds", type=float, default=240.0)
    walk.set_defaults(func="walk")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]
    except Exception:
        pass
    args = build_parser().parse_args(argv)
    settings = get_settings()
    setup_logging(args.log_level or settings.log_level, settings.log_dir)
    if args.month:
        import re as _re

        if not _re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", args.month):
            print("--month 必须形如 YYYY-MM", file=sys.stderr)
            return EXIT_USAGE
    targets = _load_targets(args)
    if args.command == "plan":
        _print_plan(targets, as_json=args.json)
        return EXIT_OK
    if not targets:
        print("没有待补采图片")
        return EXIT_OK
    wxid = _resolve_account(targets, args.account)
    if args.command == "sweep":
        return _run_sweep(args, targets, wxid)
    if args.command == "guided":
        return _run_guided(args, targets, wxid)
    if args.command == "walk":
        return _run_walk(args, targets, wxid)
    return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
