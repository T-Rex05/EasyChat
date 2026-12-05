"""Hermes 工作区边界守卫契约：挂在内核守卫之后；无人值守拒绝，有人值守等本人决议。"""
from __future__ import annotations

import contextvars
import importlib
import sys
import threading
import time
import types

import pytest

from backend.runtime.approvals import (
    DECISION_ALLOW_ONCE,
    DECISION_ALLOW_SESSION,
    DECISION_DENY,
    ApprovalBroker,
)
from backend.runtime.hermes import boundary
from backend.runtime.hermes.boundary import BoundaryPolicy

APPROVED = {"approved": True, "message": None}
# 在 win32 与 posix 上都判为越界的命令：用户目录引用、父目录引用
ESCAPE = "cat ~/.ssh/id_rsa"


class _FakeTerminal:
    """terminal_tool 替身：记录调用，按脚本返回内核的判定。"""

    def __init__(self, decision: dict | None = None) -> None:
        self.decision = decision if decision is not None else dict(APPROVED)
        self.calls: list[tuple] = []

    def _check_all_guards(self, command, env_type, has_host_access=False):
        self.calls.append((command, env_type, has_host_access))
        return dict(self.decision)


@pytest.fixture
def hermes(monkeypatch):
    module = _FakeTerminal()
    monkeypatch.setitem(sys.modules, "tools.terminal_tool", module)
    boundary.uninstall()
    boundary.install()
    yield module
    boundary.uninstall()


def _guard(command, env_type="local"):
    return importlib.import_module("tools.terminal_tool")._check_all_guards(command, env_type)


def _bind(*, source="wechat", approvals=None):
    return boundary.bind_policy(BoundaryPolicy(
        workspace=r"E:\work\repo", approvals=approvals, source=source))


def _web_run(broker: ApprovalBroker):
    return broker.bind(run_id="run_a", session_id="sess_1", owner_id=7, source="web")


def _wait_pending(broker: ApprovalBroker) -> None:
    deadline = time.monotonic() + 5
    while broker.pending_count() == 0:
        assert time.monotonic() < deadline, "审批请求未进入待决议状态"
        time.sleep(0.005)


def _guard_in_thread(command: str) -> tuple[threading.Thread, dict]:
    """在别的线程里调用守卫。

    ContextVar 不会自动跨线程：新线程从空上下文开始，守卫会看到「未绑定策略」而放行。
    适配器用 ``contextvars.copy_context()`` 把上下文带进工作线程（``adapter.py:292-293``），
    这里必须做同样的事，否则测的不是真实路径。
    """
    box: dict = {}
    context = contextvars.copy_context()
    thread = threading.Thread(target=lambda: box.setdefault("result", context.run(_guard, command)),
                              daemon=True)
    thread.start()
    return thread, box


def test_guard_sits_after_hermes_and_passes_clean_commands(hermes):
    token = _bind()
    try:
        assert _guard("git status --porcelain") == APPROVED
    finally:
        boundary.reset_policy(token)
    assert hermes.calls == [("git status --porcelain", "local", False)]


def test_hermes_rejection_is_returned_untouched(hermes):
    hermes.decision = {"approved": False, "message": "BLOCKED: hardline"}
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(approvals=_web_run(broker))
    try:
        assert _guard(ESCAPE) == hermes.decision
        assert broker.pending_count() == 0      # 内核已拦截：不二次加工，也不产生审批
    finally:
        boundary.reset_policy(token)
        broker.close()


def test_unattended_escape_is_blocked_with_actionable_message(hermes):
    token = _bind()
    try:
        result = _guard(ESCAPE)
    finally:
        boundary.reset_policy(token)
    assert result["approved"] is False
    assert "BLOCKED" in result["message"] and "无人值守" in result["message"]
    assert "status" not in result          # 走内核的 blocked 分支，而不是 pending_approval


def test_web_run_without_approval_channel_is_blocked(hermes):
    token = _bind(source="web")
    try:
        result = _guard(ESCAPE)
    finally:
        boundary.reset_policy(token)
    assert result["approved"] is False and "未启用命令审批" in result["message"]


def test_attended_escape_waits_for_owner_and_reports_user_approval(hermes):
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    thread, box = _guard_in_thread(ESCAPE)
    try:
        _wait_pending(broker)
        assert thread.is_alive() and "result" not in box
        request = broker.pending_for_session(7, "sess_1")
        assert request.command == ESCAPE and "离开会话工作区" in request.description
        broker.resolve(owner_id=7, approval_id=request.approval_id, decision=DECISION_ALLOW_ONCE)
        thread.join(5)
        result = box["result"]
        assert result["approved"] is True and result["message"] is None
        assert result["user_approved"] is True                    # 内核据此记录「经用户批准」
        assert result["description"] and result["description"] in request.description
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_attended_deny_blocks_the_command(hermes):
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    thread, box = _guard_in_thread(ESCAPE)
    try:
        _wait_pending(broker)
        broker.resolve(owner_id=7, approval_id=broker.pending_for_session(7, "sess_1").approval_id,
                       decision=DECISION_DENY)
        thread.join(5)
        assert box["result"]["approved"] is False and "用户没有批准" in box["result"]["message"]
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_allow_session_stops_asking_for_the_rest_of_the_run(hermes):
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    thread, box = _guard_in_thread(ESCAPE)
    try:
        _wait_pending(broker)
        broker.resolve(owner_id=7, approval_id=broker.pending_for_session(7, "sess_1").approval_id,
                       decision=DECISION_ALLOW_SESSION)
        thread.join(5)
        assert box["result"]["user_approved"] is True
        assert _guard("cd ..") == APPROVED            # 同一 run 内的后续越界不再询问
        assert broker.pending_count() == 0
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_container_backend_and_unbound_context_are_not_guarded(hermes):
    token = _bind()
    try:
        assert _guard(ESCAPE, env_type="docker") == APPROVED
    finally:
        boundary.reset_policy(token)
    assert _guard(ESCAPE) == APPROVED                 # 没有绑定策略：不是 EasyChat 发起的 run


def test_approval_card_and_log_show_a_redacted_command(hermes):
    """命令里带着密钥时，送进审批卡片与日志的是脱敏后的文本（与内核的审批提示对齐）。"""
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    secret = "curl -H \"Authorization: Bearer ghp_abcdefghijklmnopqrstuvwx\" -o ~/out.json https://x"
    thread, box = _guard_in_thread(secret)
    try:
        _wait_pending(broker)
        shown = broker.pending_for_session(7, "sess_1").command
        assert "ghp_abcdefghijklmnopqrstuvwx" not in shown and "***" in shown
        broker.resolve(owner_id=7, approval_id=broker.pending_for_session(7, "sess_1").approval_id,
                       decision=DECISION_DENY)
        thread.join(5)
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_install_is_idempotent_and_uninstall_restores_original(monkeypatch):
    module = _FakeTerminal()
    original_function = module._check_all_guards.__func__   # 绑定方法每次访问都是新对象，只能比底层函数
    monkeypatch.setitem(sys.modules, "tools.terminal_tool", module)
    boundary.uninstall()
    boundary.install()
    boundary.install()
    try:
        assert vars(module)["_check_all_guards"] is boundary._guarded
        _guard("git status")
        assert len(module.calls) == 1              # 只包一层：原函数每条命令只被调用一次
    finally:
        boundary.uninstall()
    assert module._check_all_guards.__func__ is original_function   # 还原到内核原函数


def test_install_fails_closed_when_guard_entry_is_missing(monkeypatch):
    module = types.ModuleType("tools.terminal_tool")
    monkeypatch.setitem(sys.modules, "tools.terminal_tool", module)
    boundary.uninstall()
    with pytest.raises(RuntimeError, match="_check_all_guards"):
        boundary.install()
    assert not hasattr(module, "_check_all_guards")   # 安装失败不留半成品


# ── C2：同一条命令的双重审批合并 ──────────────────────────────────────────────
# Scientist 的 $9 是单判定点（一次工具调用一个决策、reason 合并所有轴）。
# EasyChat 分内核（dangerous/tirith）与 boundary（越界/提权）两道闸；当内核刚就
# 同一条命令拿到本人批准、且 boundary 想问的原因全是提权类（内核对 sudo -l/-s、
# Start-Process -Verb RunAs 的描述就是提权），二次询问不提供新信息，跳过；
# 工作区越界轴内核看不到，仍要单独确认。

SUDO_FLAGS = "sudo -l --user=root"          # 内核 DANGEROUS_PATTERNS 命中 + boundary PRIVILEGE
ESCAPE_AND_SUDO = "sudo -s cat ~/.ssh/id_rsa"  # 内核命中的 sudo 标志 + 工作区越界


def _approved_by_kernel(decision_extra: dict | None = None) -> dict:
    result = dict(APPROVED)
    result["user_approved"] = True
    result["description"] = "flagged as dangerous"
    result.update(decision_extra or {})
    return result


def test_kernel_user_approval_covers_privilege_only_escape(hermes):
    hermes.decision = _approved_by_kernel()
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    try:
        result = _guard(SUDO_FLAGS)
        assert result["approved"] is True          # 不二次询问，原样放行
        assert broker.pending_count() == 0
        assert hermes.calls[-1][0] == SUDO_FLAGS
    finally:
        boundary.reset_policy(token)
        broker.close()


def test_kernel_user_approval_does_not_cover_workspace_escape(hermes):
    hermes.decision = _approved_by_kernel()
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    thread, box = _guard_in_thread(ESCAPE_AND_SUDO)
    try:
        _wait_pending(broker)
        request = broker.pending_for_session(7, "sess_1")
        assert request is not None
        assert "工作区越界" in request.description        # 描述注明此次确认的轴
        assert "危险模式已获批准" in request.description
        broker.resolve(owner_id=7, approval_id=request.approval_id,
                       decision=DECISION_ALLOW_ONCE)
        thread.join(5)
        assert box["result"]["approved"] is True
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_kernel_rejection_still_passes_through_without_boundary_ask(hermes):
    hermes.decision = {"approved": False, "message": "BLOCKED: dangerous"}
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=_web_run(broker))
    try:
        assert _guard(SUDO_FLAGS) == hermes.decision
        assert broker.pending_count() == 0
    finally:
        boundary.reset_policy(token)
        broker.close()
