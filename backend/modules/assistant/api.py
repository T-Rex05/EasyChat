"""Assistant 统一执行入口（架构 §4）：Web/微信/定时任务共用。

submit 持久化接收/去重/入队后立即返回，不等模型完成；
重复请求返回相同 run，不重跑工具。队列满明确 busy。
"""
from __future__ import annotations

from typing import Any, AsyncIterator

from backend.modules.assistant.contracts import LEGACY_THREAD_RE, RunCommand, RunEvent, RunReceipt
from backend.modules.assistant.dispatcher import RunDispatcher
from backend.modules.assistant.events import EventBus
from backend.modules.assistant.repository import (
    RUN_CANCELLED,
    AssistantRepository,
    normalize_channel_scope,
)
from backend.platform.sqlite import Database, utc_now_iso
from backend.shared.context import Principal
from backend.shared.errors import BusyError, CapabilityUnavailableError, InvalidInputError, NotFoundError

DEFAULT_WAIT_CAPACITY = 32


class AssistantService:
    def __init__(
        self,
        db: Database,
        *,
        runtime: Any,
        models: Any,
        access: Any,
        on_run_finished=None,
        profiles: Any = None,
        memory: Any = None,
        wait_capacity: int = DEFAULT_WAIT_CAPACITY,
        approvals: Any | None = None,
    ) -> None:
        self.db = db
        self.repo = AssistantRepository(db)
        self.events = EventBus()
        self.dispatcher = RunDispatcher(
            repo=self.repo, events=self.events, runtime=runtime,
            models=models, access=access, on_run_finished=on_run_finished,
            profiles=profiles, memory=memory,
        )
        self.access = access
        self.wait_capacity = wait_capacity
        self.approvals = approvals

    # ---- 生命周期 ------------------------------------------------------------------

    def set_source_for_session(self, lookup) -> None:
        """bootstrap 晚绑定：session → 渠道来源标识（ToolContext 用）。"""
        self.dispatcher.source_for_session = lookup

    def set_skills(self, skills) -> None:
        """bootstrap 晚绑定：技能服务（assistant 先于 skills 装配，WP-C）。"""
        self.dispatcher.skills = skills

    async def start(self) -> None:
        await self.dispatcher.start()

    async def aclose(self) -> None:
        await self.dispatcher.stop()

    # ---- 会话 ------------------------------------------------------------------

    def messages_for_run_tx(self, conn: Any, owner_id: int, run_id: str) -> list[dict[str, Any]]:
        """公开的事务内投影读取，供 run 终态回调使用；不暴露 repository。"""
        return self.repo.messages_for_run_tx(conn, owner_id, run_id)

    async def create_session(
        self,
        principal: Principal,
        *,
        source: str = "web",
        external_chat_id: str = "",
        title: str = "",
        channel_account_id: str = "",
    ) -> str:
        return self.repo.create_session(
            owner_id=principal.user_id, source=source,
            channel_account_id=normalize_channel_scope(channel_account_id),
            external_chat_id=external_chat_id, title=title,
        )

    async def get_or_create_session(
        self,
        principal: Principal,
        *,
        external_chat_id: str,
        source: str = "web",
        channel_account_id: str = "",
        title: str = "",
    ) -> str:
        """按外部会话标识解析（旧 thread_id 格式迁移）；归属 owner 唯一。

        传入 source/channel_account_id 时按渠道隔离解析：不同机器人账号下的
        同一 external_chat_id 不会命中同一会话。
        """
        existing = self.repo.find_session_by_external_chat(
            principal.user_id,
            external_chat_id,
            source=source,
            channel_account_id=channel_account_id,
        )
        if existing is not None:
            return str(existing["id"])
        return await self.create_session(
            principal, source=source, external_chat_id=external_chat_id,
            channel_account_id=channel_account_id, title=title[:60],
        )

    def require_chat_access(self, principal: Principal) -> Principal:
        principal = self.access.validate_principal(principal)
        self.access.require_permission(principal, "chat.use")
        return principal

    async def list_sessions(self, principal: Principal, limit: int = 50, offset: int = 0) -> list[dict]:
        principal = self.require_chat_access(principal)
        return self.repo.list_sessions(principal.user_id, limit=limit, offset=offset)

    async def get_session(self, principal: Principal, session_id: str) -> dict | None:
        """按 owner 读取会话元数据；不存在/不属于该 owner 时返回 None。"""
        try:
            return self.repo.get_session(session_id, owner_id=principal.user_id)
        except NotFoundError:
            return None

    async def session_messages(self, principal: Principal, session_id: str) -> list[dict]:
        """UI 投影消息（仅 owner；投影不是模型历史）。"""
        principal = self.require_chat_access(principal)
        session = self.repo.get_session(session_id, owner_id=principal.user_id)
        conn = self.db.connect()
        try:
            rows = conn.execute(
                "SELECT id, run_id, role, content, status, created_at FROM conversations "
                "WHERE session_id=? AND owner_id=? ORDER BY id",
                (session["id"], principal.user_id),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    async def register_attachment(
        self,
        principal: Principal,
        *,
        file_name: str,
        file_path: str,
        mime: str = "",
        file_size: int = 0,
        sha256: str = "",
        session_id: str = "",
        stored_file_id: str = "",
    ) -> str:
        """登记渠道收到/生成的文件引用（大内容在文件系统，DB 只存元信息）。

        `stored_file_id` 关联 files 模块的原件权威；旧调用不传时行为不变。
        """
        principal = self.access.validate_principal(principal)
        if not file_name or not (file_path or stored_file_id):
            raise InvalidInputError("附件缺少文件名或路径")
        return self.repo.create_attachment(
            owner_id=principal.user_id,
            file_name=file_name[:255],
            file_path=file_path,
            file_size=max(0, int(file_size)),
            mime=mime[:120],
            sha256=sha256,
            session_id=session_id,
            stored_file_id=stored_file_id,
        )

    async def get_attachment(self, principal: Principal, attachment_id: str) -> dict:
        """按 owner 读附件元数据（含 stored_file_id，供 files 解析原件）。"""
        principal = self.access.validate_principal(principal)
        return self.repo.get_attachment(attachment_id, owner_id=principal.user_id)

    # ---- 提交 ------------------------------------------------------------------

    async def submit(self, command: RunCommand) -> RunReceipt:
        principal = self.require_chat_access(command.principal)

        session = self.repo.get_session(command.session_id, owner_id=principal.user_id)
        if not session["active"]:
            raise InvalidInputError("会话已停用")
        if not command.text.strip() and not command.attachment_ids:
            raise InvalidInputError("消息内容为空")
        if not command.client_message_id:
            raise InvalidInputError("缺少 client_message_id")

        scope = normalize_channel_scope(command.channel_account_id)
        queued = self._count_queued()
        if queued >= self.wait_capacity:
            raise BusyError(f"等待队列已满（{queued}/{self.wait_capacity}），请稍后重试")

        run_id, duplicate = self.repo.create_run(
            owner_id=principal.user_id,
            session_id=str(session["id"]),
            source=command.source,
            channel_account_scope=scope,
            client_message_id=command.client_message_id,
            input_summary=command.text,
            attachment_ids=list(command.attachment_ids),
        )
        if not duplicate:
            self._persist_user_message(str(session["id"]), principal.user_id, run_id,
                                       command.source, command.text)
            self.events.publish(run_id, "accepted", {"session_id": str(session["id"])})
            self.events.publish(run_id, "queued", {"position": queued + 1})
        state = self.repo.get_run(run_id)["status"]
        return RunReceipt(run_id=run_id, session_id=str(session["id"]), state=state, duplicate=duplicate)

    def _persist_user_message(self, session_id: str, owner_id: int, run_id: str,
                              source: str, text: str) -> None:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO conversations(session_id, owner_id, run_id, role, content, status, "
                "chat_mode, source, seq, created_at, updated_at) "
                "VALUES(?,?,?,?,?,1,'normal',?,0,?,?)",
                (session_id, owner_id, run_id, "user", text, source, now, now),
            )

    def _count_queued(self) -> int:
        return self.dispatcher._count_queued()

    # ---- 订阅 / 取消 ---------------------------------------------------------------

    def _require_run_access(self, principal: Principal, run_id: str) -> dict:
        run = self.repo.get_run(run_id)
        if int(run["owner_id"]) != principal.user_id:
            # 不泄露他人 run 的存在性
            raise NotFoundError(f"run 不存在: {run_id}")
        return run

    def iter_events(self, principal: Principal, run_id: str, after_seq: int = 0) -> AsyncIterator[RunEvent]:
        """订阅 run 事件流（owner 校验后）。注意与 self.events(EventBus) 属性区分。"""
        principal = self.require_chat_access(principal)
        run = self._require_run_access(principal, run_id)
        return self.events.subscribe(principal, int(run["owner_id"]), run_id, after_seq=after_seq)

    async def cancel(self, principal: Principal, run_id: str) -> bool:
        self._require_run_access(principal, run_id)
        status = await self.dispatcher.request_cancel(run_id)
        return status in (RUN_CANCELLED, "cancel_requested")

    # ---- 命令执行审批 ---------------------------------------------------------------

    def _approval_session_id(self, principal: Principal, thread_id: str) -> str:
        """审批端点的 thread_id 解析：与会话归属校验一致，但不创建会话。"""
        principal = self.require_chat_access(principal)
        if not thread_id:
            raise InvalidInputError("缺少 thread_id")
        if thread_id.startswith("wx_"):
            raise InvalidInputError("微信会话请走渠道入口")
        if thread_id.startswith("sess_"):
            self.repo.get_session(thread_id, owner_id=principal.user_id)  # 归属校验
            return thread_id
        if LEGACY_THREAD_RE.match(thread_id):
            existing = self.repo.find_session_by_external_chat(principal.user_id, thread_id, source="web")
            if existing is None:
                raise NotFoundError(f"会话不存在: {thread_id}")
            return str(existing["id"])
        raise InvalidInputError(f"无法识别的 thread_id 格式: {thread_id[:40]}")

    def pending_approval(self, principal: Principal, thread_id: str) -> dict[str, Any]:
        """会话当前待决议的命令审批（页面切换后恢复审批卡片）。"""
        principal = self.require_chat_access(principal)
        session_id = self._approval_session_id(principal, thread_id)
        request = self.approvals.pending_for_session(principal.user_id, session_id) if self.approvals else None
        if request is None:
            return {"pending": False, "thread_id": thread_id}
        return {"pending": True, "thread_id": thread_id, **request.public()}

    def resolve_approval(self, principal: Principal, *, thread_id: str, approval_id: str,
                         decision: str) -> dict[str, Any]:
        """由 run 的 owner 决议。身份来自认证后的 Principal，不来自请求体。"""
        principal = self.require_chat_access(principal)
        session_id = self._approval_session_id(principal, thread_id)
        if self.approvals is None:
            raise CapabilityUnavailableError("命令审批未启用（EASYCHAT_EXEC_APPROVAL_ENABLED）")
        self.approvals.resolve(
            owner_id=principal.user_id, approval_id=approval_id, decision=decision,
            session_id=session_id,
        )
        return {"ok": True, "approval_id": approval_id, "decision": decision}

    async def run_status(self, principal: Principal, run_id: str) -> dict:
        principal = self.require_chat_access(principal)
        run = self._require_run_access(principal, run_id)
        return {
            "run_id": str(run["id"]),
            "session_id": str(run["session_id"]),
            "status": str(run["status"]),
            "error": run["error"],
            "created_at": run["created_at"],
            "finished_at": run["finished_at"],
        }

    # ---- 历史投影 ------------------------------------------------------------------

    async def rename_session(self, principal: Principal, session_id: str, title: str) -> None:
        principal = self.require_chat_access(principal)
        session = self.repo.get_session(session_id, owner_id=principal.user_id)
        with self.db.transaction() as conn:
            conn.execute("UPDATE sessions SET title=?, updated_at=? WHERE id=?",
                         (title[:120], utc_now_iso(), session["id"]))

    async def delete_session(self, principal: Principal, session_id: str) -> None:
        """停用会话（active=0，保留数据）；投影行按旧语义标删除。"""
        principal = self.require_chat_access(principal)
        session = self.repo.get_session(session_id, owner_id=principal.user_id)
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute("UPDATE sessions SET active=0, updated_at=? WHERE id=?", (now, session["id"]))
            conn.execute("UPDATE conversations SET status=0, updated_at=? WHERE session_id=? AND owner_id=?",
                         (now, session["id"], principal.user_id))
