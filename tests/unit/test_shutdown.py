from __future__ import annotations

from unittest.mock import Mock

from wechat_mobile_office_archive.__main__ import _stop_worker


def test_stop_worker_exits_after_graceful_stop():
    worker = Mock()
    worker.is_alive.side_effect = [False]
    stop_event = Mock()

    _stop_worker(worker, stop_event)

    stop_event.set.assert_called_once_with()
    worker.join.assert_called_once_with(timeout=10)
    worker.terminate.assert_not_called()


def test_stop_worker_escalates_when_worker_ignores_stop():
    worker = Mock()
    worker.is_alive.side_effect = [True, True, False]
    stop_event = Mock()

    _stop_worker(worker, stop_event)

    assert worker.join.call_args_list[0].kwargs == {"timeout": 10}
    assert worker.join.call_args_list[1].kwargs == {"timeout": 5}
    worker.terminate.assert_called_once_with()


def test_stop_worker_kills_worker_when_terminate_is_ignored():
    worker = Mock()
    worker.is_alive.side_effect = [True, True, True, False]
    stop_event = Mock()

    _stop_worker(worker, stop_event)

    worker.terminate.assert_called_once_with()
    worker.kill.assert_called_once_with()
    assert [call.kwargs["timeout"] for call in worker.join.call_args_list] == [10, 5, 5]
