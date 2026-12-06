import importlib
import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from click.testing import CliRunner

from wechat_cli.core.messages import (
    _find_msg_tables_for_user,
    _normalize_message_db_key,
    collect_chat_history,
)


TABLE_NAME = "Msg_00000000000000000000000000000000"


def _create_message_db(path, rows):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            f"""
            CREATE TABLE [{TABLE_NAME}] (
                local_id INTEGER PRIMARY KEY,
                server_id INTEGER,
                local_type INTEGER,
                create_time INTEGER,
                real_sender_id INTEGER,
                message_content TEXT,
                WCDB_CT_message_content INTEGER
            )
            """
        )
        conn.executemany(
            f"INSERT INTO [{TABLE_NAME}] VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()


class FakeCache:
    def __init__(self, paths):
        self.paths = paths

    def get(self, rel_key):
        return self.paths.get(rel_key)


class MessageRecordTests(unittest.TestCase):
    def test_normalizes_source_database_key(self):
        self.assertEqual(
            _normalize_message_db_key(r"message\MESSAGE_3.DB"),
            "message/message_3.db",
        )

    def test_normalizes_biz_source_database_key(self):
        self.assertEqual(
            _normalize_message_db_key(r"message\BIZ_MESSAGE_0.DB"),
            "message/biz_message_0.db",
        )

    def test_normalizes_nested_source_database_key(self):
        self.assertEqual(
            _normalize_message_db_key(r"message\archive\MESSAGE_0.DB"),
            "message/archive/message_0.db",
        )

    def test_discovers_stable_source_database_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "cache.db"
            _create_message_db(db_path, [(1, 10, 1, 100, 0, "hello", None)])
            username = "test-user"
            expected_table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
            with closing(sqlite3.connect(db_path)) as conn:
                conn.execute(f"ALTER TABLE [{TABLE_NAME}] RENAME TO [{expected_table}]")
                conn.commit()

            tables = _find_msg_tables_for_user(
                username,
                [r"message\message_3.db"],
                FakeCache({r"message\message_3.db": str(db_path)}),
            )

            self.assertEqual(tables[0]["source_db"], "message/message_3.db")

    def test_discovers_nested_source_database_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "cache.db"
            _create_message_db(db_path, [(1, 10, 1, 100, 0, "hello", None)])
            username = "test-user"
            expected_table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
            with closing(sqlite3.connect(db_path)) as conn:
                conn.execute(f"ALTER TABLE [{TABLE_NAME}] RENAME TO [{expected_table}]")
                conn.commit()

            tables = _find_msg_tables_for_user(
                username,
                [r"message\archive\message_0.db"],
                FakeCache({r"message\archive\message_0.db": str(db_path)}),
            )

            self.assertEqual(tables[0]["source_db"], "message/archive/message_0.db")

    def test_discovers_biz_source_database_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "cache.db"
            _create_message_db(db_path, [(1, 10, 1, 100, 0, "hello", None)])
            username = "test-user"
            expected_table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
            with closing(sqlite3.connect(db_path)) as conn:
                conn.execute(f"ALTER TABLE [{TABLE_NAME}] RENAME TO [{expected_table}]")
                conn.commit()

            tables = _find_msg_tables_for_user(
                username,
                [r"message\biz_message_0.db"],
                FakeCache({r"message\biz_message_0.db": str(db_path)}),
            )

            self.assertEqual(tables[0]["source_db"], "message/biz_message_0.db")

    def test_structured_records_keep_shard_identity_and_server_id_precision(self):
        large_server_id = 9223372036854775000
        with tempfile.TemporaryDirectory() as tmp:
            first_db = Path(tmp) / "first.db"
            second_db = Path(tmp) / "second.db"
            _create_message_db(first_db, [(1, large_server_id, 1, 100, 0, "first", None)])
            _create_message_db(second_db, [(1, 0, 1, 100, 0, "second", None)])
            ctx = {
                "query": "test",
                "username": "test-user",
                "display_name": "Test User",
                "db_path": str(first_db),
                "table_name": TABLE_NAME,
                "message_tables": [
                    {
                        "db_path": str(first_db),
                        "source_db": "message/message_0.db",
                        "table_name": TABLE_NAME,
                    },
                    {
                        "db_path": str(second_db),
                        "source_db": "message/message_1.db",
                        "table_name": TABLE_NAME,
                    },
                ],
                "is_group": False,
            }

            records, failures = collect_chat_history(
                ctx,
                {},
                lambda username, names: names.get(username, username),
                limit=10,
                structured=True,
            )

            self.assertEqual(failures, [])
            self.assertEqual(len(records), 2)
            by_source = {record["source_db"]: record for record in records}
            self.assertEqual(
                by_source["message/message_0.db"]["server_id"],
                str(large_server_id),
            )
            self.assertIsNone(by_source["message/message_1.db"]["server_id"])
            self.assertEqual(
                {record["local_id"] for record in records},
                {1},
            )


class HistoryCommandTests(unittest.TestCase):
    def setUp(self):
        self.module = importlib.import_module("wechat_cli.commands.history")
        self.app = SimpleNamespace(
            msg_db_keys=[],
            cache=object(),
            decrypted_dir="",
            db_dir="",
            display_name_fn=lambda username, names: username,
        )
        self.chat_ctx = {
            "display_name": "Test User",
            "username": "test-user",
            "is_group": False,
            "db_path": "test.db",
        }
        self.record = {
            "server_id": "9223372036854775000",
            "source_db": "message/message_0.db",
            "local_id": 1,
            "local_type": 1,
            "create_time": 100,
            "time": "1970-01-01 00:01",
            "sender": "Test User",
            "sender_username": "test-user",
            "content": "hello",
            "msg_type": "文本",
            "text": "[1970-01-01 00:01] Test User: hello",
        }

    def test_json_output_uses_schema_v2_and_keeps_legacy_messages(self):
        with (
            patch.object(self.module, "resolve_chat_context", return_value=self.chat_ctx),
            patch.object(self.module, "get_contact_names", return_value={}),
            patch.object(self.module, "collect_chat_history", return_value=([self.record], [])) as collect,
        ):
            result = CliRunner().invoke(
                self.module.history,
                ["test", "--format", "json"],
                obj=self.app,
            )

        self.assertEqual(result.exit_code, 0, result.output)
        payload = json.loads(result.output)
        self.assertEqual(payload["message_schema_version"], 2)
        self.assertEqual(payload["messages"], [self.record["text"]])
        self.assertEqual(payload["message_records"], [self.record])
        self.assertTrue(collect.call_args.kwargs["structured"])

    def test_text_output_remains_plain_text(self):
        line = self.record["text"]
        with (
            patch.object(self.module, "resolve_chat_context", return_value=self.chat_ctx),
            patch.object(self.module, "get_contact_names", return_value={}),
            patch.object(self.module, "collect_chat_history", return_value=([line], [])) as collect,
        ):
            result = CliRunner().invoke(
                self.module.history,
                ["test", "--format", "text"],
                obj=self.app,
            )

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn(line, result.output)
        self.assertNotIn("message_schema_version", result.output)
        self.assertFalse(collect.call_args.kwargs["structured"])


if __name__ == "__main__":
    unittest.main()
