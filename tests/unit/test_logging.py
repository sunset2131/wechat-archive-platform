import logging

from wechat_mobile_office_archive.logging import AccessLogWithoutQuery


def test_access_log_retains_path_and_status_without_search_values():
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1", "GET", "/api/v1/reader/messages?q=private-search", "1.1", 200),
        None,
    )
    assert AccessLogWithoutQuery().filter(record)
    assert record.getMessage() == '127.0.0.1 - "GET /api/v1/reader/messages HTTP/1.1" 200'
