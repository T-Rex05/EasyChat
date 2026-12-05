"""命令执行审批闸门（runtime 公共层，不依赖 Hermes）。

一个判定点承接全部「命令需要人工确认」的来源：

- 无人值守的 run（微信 / 定时 / 记忆 / 演化 / 超级代理）**永不询问**，立即拒绝；
- 有人值守的 run（Web）在 ApprovalBroker 存在时阻塞等待本人决议；
- 超时、容量满、run 取消或结束、broker 关闭，一律 ``deny``。

决议映射到 Hermes 审批回调的返回值：``allow-once`` → ``once``，
``allow-session`` → ``session``（作用域由调用方按 run 隔离），``deny`` → ``deny``。
不提供 ``always``：Web 端不得写入进程级永久放行。

线程模型：``request()`` 在执行 run 的工作线程里阻塞；``resolve()`` 可从任意线程
调用。回调 ``on_event`` 可能从任一线程触发，调用方需自行保证线程安全。
"""
from __future__ import annotations

import logging
import math
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from backend.shared.errors import ConflictError, InvalidInputError, NotFoundError

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_MAX_PENDING = 8

# 只有这些来源的 run 背后有可即时响应的人；其余来源一律按无人值守处理。
ATTENDED_SOURCES = frozenset({"web"})

DECISION_ALLOW_ONCE = "allow-once"
DECISION_ALLOW_SESSION = "allow-session"
DECISION_DENY = "deny"
DECISIONS = frozenset({DECISION_ALLOW_ONCE, DECISION_ALLOW_SESSION, DECISION_DENY})

# Hermes 审批回调的返回值
CHOICE_ONCE = "once"
CHOICE_SESSION = "session"
CHOICE_DENY = "deny"
_CHOICE_BY_DECISION = {
    DECISION_ALLOW_ONCE: CHOICE_ONCE,
    DECISION_ALLOW_SESSION: CHOICE_SESSION,
    DECISION_DENY: CHOICE_DENY,
}

EVENT_REQUESTED = "approval_requested"
EVENT_RESOLVED = "approval_resolved"

# 审批请求里给界面的命令/说明长度上限（内核已脱敏，这里只做展示截断）
MAX_COMMAND_CHARS = 2000
MAX_DESCRIPTION_CHARS = 400


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    """一条待决议的审批请求（对外只读视图，不含 owner）。"""

    approval_id: str
    run_id: str
    session_id: str
    command: str
    description: str
    timeout_seconds: float
    created_at: float
    deadline: float

    def public(self) -> dict[str, Any]:
        """给 SSE / HTTP 的载荷；expires_at 为 Unix 秒。"""
        return {
            "approval_id": self.approval_id,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "command": self.command,
            "description": self.description,
            "timeout_seconds": self.timeout_seconds,
            "expires_at": self.deadline,
        }


@dataclass(slots=True)
class _Pending:
    request: ApprovalRequest
    owner_id: int
    source: str
    event: threading.Event
    decision: str = ""
    reason: str = ""


class RunApprovals:
    """单个 run 的审批入口；由 ``ApprovalBroker.bind`` 创建。

    ``request()`` 是工作线程里的阻塞调用，返回 Hermes 审批回调约定的 choice。
    """

    def __init__(self, broker: ApprovalBroker, *, run_id: str, session_id: str, owner_id: int,
                 source: str, on_event: Callable[[str, dict[str, Any]], None] | None = None) -> None:
        self._broker = broker
        self.run_id = run_id
        self.session_id = session_id
        self.owner_id = owner_id
        self.source = source
        self._on_event = on_event

    @property
    def attended(self) -> bool:
        return self.source in ATTENDED_SOURCES

    def request(self, command: str, description: str = "") -> str:
        """请求人工决议。无人值守的 run 立即拒绝，不产生待办。"""
        shown = str(command or "")[:MAX_COMMAND_CHARS]
        reason_text = str(description or "")[:MAX_DESCRIPTION_CHARS]
        if not self.attended:
            logger.warning(
                "[exec-approval] decision=deny reason=unattended run_id=%s source=%s command=%r description=%r",
                self.run_id, self.source, shown[:160], reason_text[:200],
            )
            return CHOICE_DENY
        return self._broker._request(self, shown, reason_text)


class ApprovalBroker:
    """进程内审批闸门：等待、决议、超时、容量与按 run 取消。"""

    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_pending: int = DEFAULT_MAX_PENDING,
        clock: Callable[[], float] = time.time,
    ) -> None:
        timeout = float(timeout_seconds)
        if not (timeout > 0 and math.isfinite(timeout)):
            raise ValueError(f"审批超时必须是正有限秒数: {timeout_seconds!r}")
        self.timeout_seconds = timeout
        self.max_pending = max(1, int(max_pending))
        self._clock = clock
        self._lock = threading.Lock()
        self._pending: dict[str, _Pending] = {}
        self._by_run: dict[str, set[str]] = {}
        self._by_session: dict[tuple[int, str], set[str]] = {}
        self._closed = False

    # ---- 绑定 ------------------------------------------------------------------

    def bind(self, *, run_id: str, session_id: str, owner_id: int, source: str,
             on_event: Callable[[str, dict[str, Any]], None] | None = None) -> RunApprovals:
        return RunApprovals(
            self, run_id=run_id, session_id=session_id, owner_id=owner_id, source=source,
            on_event=on_event,
        )

    # ---- 等待（工作线程） --------------------------------------------------------

    def _request(self, run: RunApprovals, command: str, description: str) -> str:
        on_event = run._on_event
        with self._lock:
            if self._closed:
                decision, reason, approval_id = DECISION_DENY, "broker_closed", ""
            elif len(self._pending) >= self.max_pending:
                decision, reason, approval_id = DECISION_DENY, "capacity", ""
            else:
                approval_id = secrets.token_urlsafe(24)
                now = self._clock()
                req = ApprovalRequest(
                    approval_id=approval_id, run_id=run.run_id, session_id=run.session_id,
                    command=command, description=description,
                    timeout_seconds=self.timeout_seconds, created_at=now,
                    deadline=now + self.timeout_seconds,
                )
                pending = _Pending(request=req, owner_id=run.owner_id, source=run.source,
                                   event=threading.Event())
                self._pending[approval_id] = pending
                self._by_run.setdefault(run.run_id, set()).add(approval_id)
                self._by_session.setdefault((run.owner_id, run.session_id), set()).add(approval_id)
                decision = ""
                reason = ""
        if decision:
            self._log(run, decision, reason, command, description)
            return CHOICE_DENY

        if on_event is not None:
            self._emit(on_event, EVENT_REQUESTED, req.public())
        pending.event.wait(timeout=self.timeout_seconds)
        with self._lock:
            self._forget(approval_id)
            decision = pending.decision
            reason = pending.reason
        if not decision:
            decision, reason = DECISION_DENY, "timeout"
        if on_event is not None:
            self._emit(on_event, EVENT_RESOLVED, {
                "approval_id": approval_id, "run_id": run.run_id, "session_id": run.session_id,
                "decision": decision, "reason": reason,
            })
        self._log(run, decision, reason, command, description, approval_id)
        return _CHOICE_BY_DECISION[decision]

    # ---- 决议（任意线程） --------------------------------------------------------

    def resolve(self, *, owner_id: int, approval_id: str, decision: str,
                session_id: str = "") -> ApprovalRequest:
        """由 run 的 owner 决议。不存在、已决议或不属于该 owner 统一按「不存在」处理（不泄露存在性）。

        ``session_id`` 非空时必须与请求所属会话一致，否则同样视为不存在。
        """
        if decision not in DECISIONS:
            raise InvalidInputError(f"非法的审批决议: {decision}")
        with self._lock:
            pending = self._pending.get(approval_id)
            if (pending is None or pending.owner_id != owner_id
                    or (session_id and pending.request.session_id != session_id)):
                raise NotFoundError("审批请求不存在或已过期")
            if pending.decision:
                # 已被取消/关闭/另一处决议抢先处理：如实报告冲突，不假装决议生效
                raise ConflictError("审批请求已被处理")
            pending.decision = decision
            pending.reason = "user"
            # 决议与唤醒在同一把锁内成对出现：等待线程永远能看到「有决议 ⇔ 被唤醒」
            pending.event.set()
            return pending.request

    # ---- 查询 ------------------------------------------------------------------

    def pending_for_session(self, owner_id: int, session_id: str) -> ApprovalRequest | None:
        """会话当前最早的待决议请求（断线重连后恢复审批卡片）。"""
        with self._lock:
            ids = self._by_session.get((owner_id, session_id), ())
            candidates = [self._pending[i].request for i in ids if i in self._pending]
        return min(candidates, key=lambda r: r.created_at) if candidates else None

    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    # ---- 释放 ------------------------------------------------------------------

    def cancel_run(self, run_id: str, reason: str = "cancelled") -> int:
        """run 被取消：其全部待决议请求立即按 deny 释放等待线程。"""
        return self._release(lambda p: p.request.run_id == run_id, reason)

    def close(self) -> int:
        """进程关闭：拒绝全部待决议请求；此后的新请求也一律 deny。"""
        with self._lock:
            self._closed = True
        return self._release(lambda _p: True, "broker_closed")

    # ---- 内部 ------------------------------------------------------------------

    def _release(self, matches: Callable[[_Pending], bool], reason: str) -> int:
        """把匹配的待决议请求全部按 deny 落定并唤醒；返回本次新落定的数量。

        已有决议的请求同样确保唤醒：任何路径写入了决议却没唤醒，都会让工作线程
        一直挂到超时。返回值只统计本次新写入 deny 的条数。
        """
        released = 0
        with self._lock:
            for pending in self._pending.values():
                if not matches(pending):
                    continue
                if not pending.decision:
                    pending.decision = DECISION_DENY
                    pending.reason = reason
                    released += 1
                pending.event.set()
        return released

    def _forget(self, approval_id: str) -> None:
        pending = self._pending.pop(approval_id, None)
        if pending is None:
            return
        run_set = self._by_run.get(pending.request.run_id)
        if run_set is not None:
            run_set.discard(approval_id)
            if not run_set:
                del self._by_run[pending.request.run_id]
        key = (pending.owner_id, pending.request.session_id)
        session_set = self._by_session.get(key)
        if session_set is not None:
            session_set.discard(approval_id)
            if not session_set:
                del self._by_session[key]

    def _emit(self, on_event: Callable[[str, dict[str, Any]], None], kind: str,
              payload: dict[str, Any]) -> None:
        try:
            on_event(kind, payload)
        except Exception:  # noqa: BLE001  事件转发失败不得影响审批本身
            logger.exception("[exec-approval] 事件转发失败 kind=%s", kind)

    def _log(self, run: RunApprovals, decision: str, reason: str, command: str,
             description: str, approval_id: str = "") -> None:
        logger.warning(
            "[exec-approval] decision=%s reason=%s run_id=%s session=%s owner=%s source=%s "
            "approval_id=%s command=%r description=%r",
            decision, reason, run.run_id, run.session_id, run.owner_id, run.source,
            approval_id or "-", command[:160], description[:200],
        )
