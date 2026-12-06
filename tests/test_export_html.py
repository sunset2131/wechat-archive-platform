from unittest import TestCase

from wechat_cli.commands.export_html import _generate_html


class HtmlExportTests(TestCase):
    def test_escapes_chat_title_sender_and_other_plain_text_fields(self):
        html = _generate_html(
            "<组名>", True, "<开始>", "<结束>",
            [{"sender": "<名称>", "time": "<时间>", "content": "<消息>", "is_self": False}],
        )
        for value in ("组名", "开始", "结束", "名称", "时间", "消息"):
            self.assertIn(f"&lt;{value}&gt;", html)
            self.assertNotIn(f"<{value}>", html)
