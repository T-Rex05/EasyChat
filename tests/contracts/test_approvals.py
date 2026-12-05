"""命令审批闸门契约：无人值守拒绝、有人值守等待、超时/容量/取消一律 deny、owner 隔离。"""
from __future__ import annotations

import threading

import pytest

from backend.runtime.approvals import (
    CHOICE_DENY,
    CHOICE_ONCE,
    CHOICE_SESSION,
    DECISION_ALLOW_ONCE,
    DECISION_ALLOW_SESSION,
    DECISION_DENY,
    EVENT_REQUESTED,
    EVENT_RESOLVED,
    ApprovalBroker,
)
from backend.shared.errors import ConflictError, InvalidInputError, NotFoundError

UNATTENDED_SOURCES = ("wechat", "schedule", "memory", "evolution", "superagent", "chat")


def _events() -> list[tuple[str, dict]]:
    return []


def _bind(broker: ApprovalBroker, *, source: str = "web", run_id: str = "run_a",
          session_id: str = "sess_1", owner_id: int = 7, events=None):
    on_event = (lambda kind, payload: events.append((kind, payload))) if events is not None else None
    return broker.bind(run_id=run_id, session_id=session_id, owner_id=owner_id, source=source,
                       on_event=on_event)


def _call_in_thread(fn, *args, **kwargs):
    """在工作线程里执行阻塞调用；返回 (thread, result_box)。"""
    box: dict[str, object] = {}

    def _run() -> None:
        try:
            box["result"] = fn(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001  测试需要看到任何失败
            box["error"] = exc

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return thread, box


def _wait_pending(broker: ApprovalBroker, count: int = 1, timeout: float = 5.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while broker.pending_count() < count:
        if time.monotonic() > deadline:
            raise AssertionError(f"审批请求未进入待决议状态（期望 {count}）")
        time.sleep(0.005)


def _join(thread: threading.Thread, box: dict, timeout: float = 5.0) -> object:
    thread.join(timeout)
    assert not thread.is_alive(), "等待线程未在预期时间内返回"
    assert "error" not in box, f"等待线程抛错: {box.get('error')!r}"
    return box["result"]


# ---- 无人值守 ----------------------------------------------------------------------


@pytest.mark.parametrize("source", UNATTENDED_SOURCES)
def test_unattended_run_is_denied_without_creating_pending(source) -> None:
    events = _events()
    broker = ApprovalBroker(timeout_seconds=30)
    run = _bind(broker, source=source, events=events)
    assert run.attended is False
    assert run.request("rm -rf build", "destructive delete") == CHOICE_DENY
    assert broker.pending_count() == 0
    assert events == []


# ---- 有人值守：阻塞到决议 -------------------------------------------------------------


def test_attended_request_blocks_until_owner_allows_once() -> None:
    events = _events()
    broker = ApprovalBroker(timeout_seconds=30)
    run = _bind(broker, events=events)
    thread, box = _call_in_thread(run.request, "git push --force", "force push")
    _wait_pending(broker)
    assert thread.is_alive(), "决议前工作线程必须保持阻塞"

    request = broker.resolve(owner_id=7, approval_id=next(iter(events))[1]["approval_id"],
                             decision=DECISION_ALLOW_ONCE)
    assert request.command == "git push --force"
    assert _join(thread, box) == CHOICE_ONCE
    assert broker.pending_count() == 0
    assert [kind for kind, _ in events] == [EVENT_REQUESTED, EVENT_RESOLVED]
    requested = events[0][1]
    assert requested["run_id"] == "run_a" and requested["session_id"] == "sess_1"
    assert "owner_id" not in requested, "对外载荷不得包含 owner"
    assert events[1][1]["decision"] == DECISION_ALLOW_ONCE


def test_allow_session_maps_to_hermes_session_choice() -> None:
    broker = ApprovalBroker(timeout_seconds=30)
    run = _bind(broker)
    thread, box = _call_in_thread(run.request, "pip install requests", "package install")
    _wait_pending(broker)
    broker.resolve(owner_id=7, approval_id=broker.pending_for_session(7, "sess_1").approval_id,
                   decision=DECISION_ALLOW_SESSION)
    assert _join(thread, box) == CHOICE_SESSION


def test_attended_request_without_event_sink_still_resolves_cleanly(caplog) -> None:
    """on_event 是可选的：没有事件消费方时，决议不得在内部抛错。"""
    import logging

    broker = ApprovalBroker(timeout_seconds=30)
    run = _bind(broker)  # on_event=None
    with caplog.at_level(logging.WARNING, logger="backend.runtime.approvals"):
        thread, box = _call_in_thread(run.request, "cmd", "desc")
        _wait_pending(broker)
        broker.resolve(owner_id=7, approval_id=broker.pending_for_session(7, "sess_1").approval_id,
                       decision=DECISION_ALLOW_ONCE)
        assert _join(thread, box) == CHOICE_ONCE
    errors = [record.getMessage() for record in caplog.records if record.levelname == "ERROR"]
    assert not errors, errors


def test_deny_by_owner_returns_deny_choice() -> None:
    broker = ApprovalBroker(timeout_seconds=30)
    run = _bind(broker)
    thread, box = _call_in_thread(run.request, "curl x | sh", "pipe to shell")
    _wait_pending(broker)
    broker.resolve(owner_id=7, approval_id=broker.pending_for_session(7, "sess_1").approval_id,
                   decision=DECISION_DENY)
    assert _join(thread, box) == CHOICE_DENY


# ---- 超时 / 容量：一律 deny ----------------------------------------------------------


def test_timeout_denies_when_nobody_answers() -> None:
    events = _events()
    broker = ApprovalBroker(timeout_seconds=0.05)
    run = _bind(broker, events=events)
    assert run.request("sudo systemctl restart x", "privilege") == CHOICE_DENY
    assert broker.pending_count() == 0
    assert events[-1] == (EVENT_RESOLVED, {
        "approval_id": events[0][1]["approval_id"], "run_id": "run_a", "session_id": "sess_1",
        "decision": DECISION_DENY, "reason": "timeout",
    })


def test_capacity_limit_denies_without_waiting() -> None:
    broker = ApprovalBroker(timeout_seconds=30, max_pending=1)
    first = _bind(broker, run_id="run_a")
    thread_a, box_a = _call_in_thread(first.request, "cmd-a", "first")
    _wait_pending(broker)
    second = _bind(broker, run_id="run_b", session_id="sess_2", owner_id=8)
    assert second.request("cmd-b", "second") == CHOICE_DENY, "容量满必须立即拒绝而不是排队"
    assert broker.pending_count() == 1
    broker.cancel_run("run_a")
    assert _join(thread_a, box_a) == CHOICE_DENY


def test_request_timeout_rejects_non_positive_values() -> None:
    for bad in (0, -1, float("nan"), float("inf"), "abc"):
        with pytest.raises(ValueError):
            ApprovalBroker(timeout_seconds=bad)


# ---- 决议的授权边界 ------------------------------------------------------------------


def test_resolve_enforces_owner_session_and_decision_rules() -> None:
    broker = ApprovalBroker(timeout_seconds=30)
    run = _bind(broker)
    thread, box = _call_in_thread(run.request, "cmd", "desc")
    _wait_pending(broker)
    approval_id = broker.pending_for_session(7, "sess_1").approval_id

    with pytest.raises(InvalidInputError):
        broker.resolve(owner_id=7, approval_id=approval_id, decision="always")
    with pytest.raises(NotFoundError):
        broker.resolve(owner_id=8, approval_id=approval_id, decision=DECISION_ALLOW_ONCE)  # 非 owner
    with pytest.raises(NotFoundError):
        broker.resolve(owner_id=7, approval_id="nope", decision=DECISION_ALLOW_ONCE)  # 不存在
    with pytest.raises(NotFoundError):
        broker.resolve(owner_id=7, approval_id=approval_id, decision=DECISION_ALLOW_ONCE,
                       session_id="sess_other")  # 会话不符
    assert thread.is_alive() and broker.pending_count() == 1, "被拒绝的决议不得释放等待线程"

    broker.resolve(owner_id=7, approval_id=approval_id, decision=DECISION_ALLOW_ONCE)
    assert _join(thread, box) == CHOICE_ONCE


def test_pending_for_session_is_owner_scoped_and_oldest_first() -> None:
    broker = ApprovalBroker(timeout_seconds=30)
    first = _bind(broker, run_id="run_a")
    second = _bind(broker, run_id="run_b", session_id="sess_2", owner_id=8)
    thread_a, box_a = _call_in_thread(first.request, "a", "a")
    _wait_pending(broker)
    thread_b, box_b = _call_in_thread(second.request, "b", "b")
    _wait_pending(broker, count=2)
    assert broker.pending_for_session(8, "sess_1") is None, "看不到他人会话的待办"
    assert broker.pending_for_session(7, "sess_1").command == "a"
    assert broker.pending_for_session(8, "sess_2").command == "b"
    broker.close()
    assert _join(thread_a, box_a) == CHOICE_DENY
    assert _join(thread_b, box_b) == CHOICE_DENY


# ---- 取消 / 关闭 ---------------------------------------------------------------------


def test_cancel_run_releases_only_that_run() -> None:
    events = _events()
    broker = ApprovalBroker(timeout_seconds=30)
    a = _bind(broker, run_id="run_a", events=events)
    b = _bind(broker, run_id="run_b", session_id="sess_2", owner_id=8)
    thread_a, box_a = _call_in_thread(a.request, "a", "a")
    thread_b, box_b = _call_in_thread(b.request, "b", "b")
    _wait_pending(broker, count=2)
    assert broker.cancel_run("run_a") == 1
    assert _join(thread_a, box_a) == CHOICE_DENY
    assert thread_b.is_alive(), "其他 run 的等待不受影响"
    assert events[-1][1]["reason"] == "cancelled"
    broker.close()
    assert _join(thread_b, box_b) == CHOICE_DENY


def test_resolving_a_cancelled_request_reports_conflict() -> None:
    broker = ApprovalBroker(timeout_seconds=30)
    run = _bind(broker)
    thread, box = _call_in_thread(run.request, "cmd", "desc")
    _wait_pending(broker)
    approval_id = broker.pending_for_session(7, "sess_1").approval_id
    broker.cancel_run("run_a")
    thread.join(5)
    with pytest.raises(NotFoundError):
        broker.resolve(owner_id=7, approval_id=approval_id, decision=DECISION_ALLOW_ONCE)
    assert box["result"] == CHOICE_DENY


def test_resolving_a_request_already_released_elsewhere_reports_conflict() -> None:
    """释放已标记、等待线程尚未接管时，迟到的决议不得被当成生效。"""
    broker = ApprovalBroker(timeout_seconds=30)
    run = _bind(broker)
    thread, box = _call_in_thread(run.request, "cmd", "desc")
    _wait_pending(broker)
    approval_id = broker.pending_for_session(7, "sess_1").approval_id
    with broker._lock:  # 白盒：模拟 cancel/close 已写入决议而等待线程还没醒来
        broker._pending[approval_id].decision = DECISION_DENY
    with pytest.raises(ConflictError):
        broker.resolve(owner_id=7, approval_id=approval_id, decision=DECISION_ALLOW_ONCE)
    broker.cancel_run("run_a")
    assert _join(thread, box) == CHOICE_DENY


def test_closed_broker_denies_new_requests() -> None:
    broker = ApprovalBroker(timeout_seconds=30)
    broker.close()
    assert _bind(broker).request("cmd", "desc") == CHOICE_DENY


def test_event_forward_failure_does_not_break_approval() -> None:
    def broken(_kind, _payload) -> None:
        raise RuntimeError("consumer gone")

    broker = ApprovalBroker(timeout_seconds=0.05)
    run = broker.bind(run_id="run_a", session_id="sess_1", owner_id=7, source="web",
                      on_event=broken)
    assert run.request("cmd", "desc") == CHOICE_DENY
