"""Hermes Runtime Adapter：ExecutionRuntime 的唯一 Hermes 整合入口（架构 §4.1）。

- 线程/回调转换：run_conversation（同步）在线程池执行，回调经队列桥接为
  RuntimeEvent 异步流；ContextVar 用 copy_context 传播到工作线程。
- Agent 缓存键含 owner/session、模型配置版本、权限/策略版本、技能摘要；
  LRU 有界（默认 8 / 闲置 15 分钟）；正在执行的实例不回收。
- 取消走 Hermes 协作式 interrupt，不用 asyncio task.cancel。
- 业务层不得导入本模块以外的任何 Hermes 内部模块。
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import queue
import time
from collections import OrderedDict
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from backend.context.tool_results.options import RECOVERY_TOOLSET, validate_options
from backend.runtime.approvals import ApprovalBroker
from backend.runtime.contracts import ALWAYS_AVAILABLE_TOOLSET, ExecutionRuntime, RuntimeEvent, RuntimeRequest
from backend.runtime.hermes.boundary import (
    BoundaryPolicy,
    bind_policy,
    install as install_boundary_guard,
    install_file_guard,
    reset_policy,
)
from backend.runtime.hermes.tools import ProjectToolRegistration
from backend.runtime.hermes.usage_bridge import begin_for_run, complete_for_run, diff, snapshot
from backend.shared.context import ExecutionContext

logger = logging.getLogger(__name__)

DEFAULT_AGENT_CACHE_SIZE = 8
DEFAULT_IDLE_TTL_SECONDS = 900


@dataclass
class _AgentHandle:
    key: tuple
    agent: Any
    last_used: float = field(default_factory=time.monotonic)
    running: bool = False
    model_provider: str = ""
    model_name: str = ""


class HermesRuntimeAdapter(ExecutionRuntime):
    """唯一 Hermes 整合点。agent_factory 可注入（测试替身/远程实现）。"""

    def __init__(
        self,
        *,
        hermes_home: Path,
        agent_factory: Callable[[RuntimeRequest, dict[str, Any]], Any] | None = None,
        runner: Callable[[Any, RuntimeRequest, Callable, Callable, Callable], dict] | None = None,
        usage: Any | None = None,
        models: Any | None = None,
        cache_size: int = DEFAULT_AGENT_CACHE_SIZE,
        idle_ttl_seconds: int = DEFAULT_IDLE_TTL_SECONDS,
        approvals: ApprovalBroker | None = None,
        boundary_enforced: bool = True,
        trusted_roots: tuple[str, ...] = (),
    ) -> None:
        self.hermes_home = Path(hermes_home)
        self._project_tools = ProjectToolRegistration(self.hermes_home)
        self._agent_factory = agent_factory  # None → 启动期解析真实 Hermes 工厂
        self._runner = runner  # None → 启动期解析 run_conversation
        self.usage = usage
        self.models = models
        self.cache_size = cache_size
        self.idle_ttl_seconds = idle_ttl_seconds
        self._result_policy = os.environ.get("EASYCHAT_CONTEXT_POLICY", "off").strip()
        if self._result_policy != "off":
            validate_options(self._result_policy)
        self._cache: OrderedDict[tuple, _AgentHandle] = OrderedDict()
        self._by_run: dict[str, _AgentHandle] = {}
        self._executions: set[asyncio.Future[None]] = set()
        self._closed = False
        self._started = False
        # 审批闸门：None = 未启用，需审批命令一律拒绝。
        # 边界守卫默认开启；关闭仅限明确接受的部署（启动日志会记录）。
        self.approvals = approvals
        self._boundary_enforced = bool(boundary_enforced)
        self._trusted_roots = tuple(trusted_roots)

    # ---- 生命周期 ----------------------------------------------------------------

    async def startup(self) -> None:
        """显式启动（lifespan 调用）：环境引导、安全工具注册、真实工厂解析。"""
        if self._started:
            return
        recovery_tools = ()
        if self._result_policy != "off":
            from backend.context.tool_results.tools import context_read, context_search

            recovery_tools = (context_read, context_search)
        self.register_extra_tools(recovery_tools)
        try:
            if self._agent_factory is None:
                self._agent_factory = self._default_agent_factory
            if self._runner is None:
                from agent.conversation_loop import run_conversation  # noqa: PLC0415  (Hermes 顶层模块)

                self._runner = self._default_runner(run_conversation)
            if self._boundary_enforced:
                # 入口缺失会抛错并终止启动：宁可起不来，也不能静默失去边界守卫
                # （终端守卫看命令文本；文件守卫看 file 工具族的结构化 path 参数）
                install_boundary_guard()
                install_file_guard()
            else:
                logger.warning("工作区边界守卫未启用：越出会话工作区的命令与文件调用不会被拦截")
        except BaseException:
            self._project_tools.close()
            raise
        self._started = True

    def _current_thread_id(self) -> str | None:
        return getattr(self, "_current_thread_ctx", None)

    def register_extra_tools(self, tools: Any) -> int:
        """注册 bootstrap 构造的业务工具（提醒/账本/收件箱等）。

        必须在 Assistant worker 与渠道监听启动前调用；重复调用幂等。
        """
        if self._closed:
            raise RuntimeError("runtime 已关闭")
        return self._project_tools.register(self._current_thread_id, tools or ())

    # ---- 会话工作区（superagent 等独立工作区执行方） --------------------------------

    def prepare_session_workspace(self, session_id: str, workspace: str) -> None:
        """把 session 的工具工作目录锚定到 workspace（terminal/file 的 CWD 覆盖）。

        键是 AIAgent 的 session_id（顶层工具调用的 task_id）；CWD-only 覆盖
        共享 default 容器，不触发沙箱隔离。业务层经 duck-typing 调用，
        不导入 Hermes 内部模块。
        """
        from backend.runtime.hermes.paths import ensure_hermes_environment

        ensure_hermes_environment(self.hermes_home)
        from tools.terminal_tool import register_task_env_overrides  # noqa: PLC0415

        register_task_env_overrides(session_id, {"cwd": str(workspace)})

    def release_session_workspace(self, session_id: str) -> None:
        from tools.terminal_tool import clear_task_env_overrides  # noqa: PLC0415

        clear_task_env_overrides(session_id)

    # ---- Agent 缓存 ----------------------------------------------------------------

    def _cache_key(self, request: RuntimeRequest, profile: dict[str, Any] | None = None) -> tuple:
        """缓存键：owner/session、模型配置版本、权限/策略版本、技能摘要。

        同 session 不同 owner、模型/权限/技能版本不同 → 不同 Agent，禁止复用。
        """
        ctx = request.context
        profile = profile if profile is not None else self._resolve_model(request)
        skills_digest = ",".join(f"{name}@{ver}" for name, ver in request.skill_versions)
        return (
            ctx.principal.user_id,
            ctx.session_id,
            ctx.source == "superagent",
            ctx.model_profile_id,
            ctx.policy_revision,
            ctx.principal.permission_revision,
            request.allowed_tools and frozenset(request.allowed_tools) or frozenset(),
            skills_digest,
            (profile.get("profile_id"), profile.get("config_version"),
             profile.get("fallback_versions", ())),
        )

    def _acquire(self, request: RuntimeRequest) -> _AgentHandle:
        self._evict_idle()
        profile = self._resolve_model(request)
        key = self._cache_key(request, profile)
        handle = self._cache.get(key)
        if handle is not None:
            self._cache.move_to_end(key)
            handle.last_used = time.monotonic()
            return handle
        agent = self._agent_factory(request, profile)
        handle = _AgentHandle(key=key, agent=agent,
                              model_provider=str(profile.get("provider", "")),
                              model_name=str(profile.get("model", "")))
        self._cache[key] = handle
        while len(self._cache) > self.cache_size:
            self._evict_one()
        return handle

    def _resolve_model(self, request: RuntimeRequest) -> dict[str, Any]:
        if self.models is not None:
            selection = self.models.select_for_run(auxiliary=True)
            profile = selection.chat
            return {
                "config_type": "URL",
                "base_url": profile.base_url,
                "api_key": None,  # 密钥由模型 Adapter 层解密注入（见 _default_agent_factory）
                "model": profile.model,
                "provider": profile.provider,
                "profile_id": profile.config_id,
                "config_version": profile.config_version,
                "fallback_versions": tuple(
                    (fallback.config_id, fallback.config_version)
                    for fallback in selection.fallback
                ),
            }
        return {"config_type": "URL", "base_url": "", "api_key": None, "model": "", "provider": ""}

    def _evict_idle(self) -> None:
        now = time.monotonic()
        stale = [k for k, h in self._cache.items()
                 if not h.running and now - h.last_used > self.idle_ttl_seconds]
        for k in stale:
            self._cache.pop(k, None)

    def _evict_one(self) -> None:
        for k, h in self._cache.items():  # LRU 顺序；跳过运行中的活跃实例
            if not h.running:
                self._cache.pop(k, None)
                return

    # ---- 执行 ----------------------------------------------------------------------

    async def execute(self, request: RuntimeRequest) -> AsyncIterator[RuntimeEvent]:
        if self._closed:
            raise RuntimeError("runtime 已关闭")
        if not self._started:
            await self.startup()
        manage_results = (self._result_policy != "off" and request.context.source in ("web", "wechat")
                          and ALWAYS_AVAILABLE_TOOLSET in request.allowed_tools)
        if manage_results:
            request = replace(request, allowed_tools=request.allowed_tools | {RECOVERY_TOOLSET})
        loop = asyncio.get_running_loop()
        handle = self._acquire(request)
        handle.running = True
        self._by_run[request.context.run_id] = handle
        events: queue.Queue = queue.Queue()
        # 审批闸门：未启用（approvals 为 None）时不绑定，需审批命令沿用「一律拒绝」。
        # 决议事件与 run 事件走同一条队列，由同一个事件循环桥接为 RuntimeEvent。
        run_approvals = (
            self.approvals.bind(
                run_id=request.context.run_id, session_id=request.context.session_id,
                owner_id=request.context.principal.user_id, source=request.context.source,
                on_event=lambda kind, payload: events.put((kind, payload)),
            )
            if self.approvals is not None else None
        )

        pre = snapshot(handle.agent)
        call_id = begin_for_run(
            self.usage,
            owner_id=request.context.principal.user_id,
            source=request.context.source if request.context.source in ("chat", "memory", "evolution", "schedule", "superagent") else "chat",
            provider=handle.model_provider,
            model=handle.model_name,
            run_id=request.context.run_id,
            session_id=request.context.session_id,
        )

        def on_delta(text: str) -> None:
            events.put(("token", {"text": text}))

        def on_reasoning(text: str) -> None:
            events.put(("thinking", {"text": text}))

        def on_step(iteration: int, prev_tools: Any) -> None:
            events.put(("tool_started", {"iteration": iteration, "tools": _safe_tools(prev_tools)}))

        def _sync_run() -> None:
            # 审计 #2：服务端 run 无人值守，Hermes 的非交互分支会默认放行全部
            # 需审批命令。这里显式离开该分支（interactive 上下文）并注册判定
            # 回调——良性命令照常执行；被 tirith/危险命令检测标记的命令经审批闸门：
            # 未启用或无人值守一律拒绝，有人值守（Web）则阻塞等待本人决议。
            # 「本会话允许」按 run 隔离：内核按 session key 缓存会话级批准，缺省
            # key 是进程级 "default"，不隔离会让一个 run 的批准串到所有用户。
            # 线程本地与 contextvar 状态都由 ExitStack 在退出时恢复。
            try:
                from tools import terminal_tool
                from tools.approval import (
                    clear_session,
                    reset_current_session_key,
                    reset_hermes_interactive_context,
                    set_current_session_key,
                    set_hermes_interactive_context,
                )

                def _approval_callback(command, description, **kwargs) -> str:
                    # 内核回调契约：(command, description, *, allow_permanent[, smart_denied])
                    # -> once/session/always/deny。不返回 always：Web 端不得写入进程级永久放行。
                    if run_approvals is None:
                        logger.warning(
                            "命令需人工审批但审批通道未启用，已拒绝 run_id=%s: %s (%s)",
                            request.context.run_id, str(command)[:160], str(description)[:200],
                        )
                        return "deny"
                    return run_approvals.request(command, description)

                # 顺序不可换：回调必须先于 interactive 上下文就位，否则装配
                # 中途失败会留下"交互模式+无回调"，内核会走 input() 兜底挂起。
                with ExitStack() as bindings:
                    terminal_tool.set_approval_callback(_approval_callback)
                    bindings.callback(terminal_tool.set_approval_callback, None)
                    interactive_token = set_hermes_interactive_context(True)
                    bindings.callback(reset_hermes_interactive_context, interactive_token)
                    session_key = f"easychat:{request.context.run_id}"
                    key_token = set_current_session_key(session_key)
                    bindings.callback(reset_current_session_key, key_token)
                    bindings.callback(clear_session, session_key)
                    if self._boundary_enforced:
                        policy_token = bind_policy(BoundaryPolicy(
                            workspace=_session_workspace(request.context),
                            approvals=run_approvals,
                            source=request.context.source,
                            trusted_roots=(*self._trusted_roots, *_program_file_roots()),
                        ))
                        bindings.callback(reset_policy, policy_token)
                    if manage_results:
                        from backend.context.tool_results.runtime import bind_runtime

                        ctx = request.context
                        bindings.enter_context(bind_runtime(
                            handle.agent, user_id=ctx.principal.user_id, thread_id=ctx.session_id,
                            enabled=True, run_local=True, result_policy=self._result_policy,
                            projection_mode="off", task_text=request.text,
                        ))
                    result = self._runner(handle.agent, request, on_delta, on_reasoning, on_step)
                post = snapshot(handle.agent)
                delta = diff(pre, post)
                complete_for_run(
                    self.usage,
                    call_id,
                    delta=delta,
                    model=handle.model_name,
                    estimated=bool(request.text),
                )
                events.put(("completed", {"result": _safe_result(result), "api_calls": delta.get("session_api_calls", 0)}))
            except BaseException as exc:  # noqa: BLE001  桥接层必须把失败转成事件
                logger.exception("run 执行失败 run_id=%s", request.context.run_id)
                events.put(("failed", {"error": str(exc)}))
            finally:
                events.put(None)

        worker_ctx = contextvars.copy_context()
        task = loop.run_in_executor(None, lambda: worker_ctx.run(_sync_run))
        self._executions.add(task)
        task.add_done_callback(self._execution_finished)
        try:
            while True:
                item = await loop.run_in_executor(None, events.get)
                if item is None:
                    break
                kind, payload = item
                yield RuntimeEvent(kind=kind, payload=payload)
                if kind in ("completed", "failed"):
                    break
            await asyncio.shield(task)
        finally:
            if self.approvals is not None:
                # run 结束（含消费者取消）：仍在等待的审批一律 deny，不留悬挂的工作线程
                self.approvals.cancel_run(request.context.run_id, reason="run_finished")
            handle.running = False
            self._by_run.pop(request.context.run_id, None)

    def _execution_finished(self, task: asyncio.Future[None]) -> None:
        self._executions.discard(task)
        if self._closed and not self._executions:
            self._project_tools.close()

    async def cancel(self, run_id: str) -> None:
        """协作式取消：interrupt 当前请求并中断子 Agent；不宣称同步工具被强杀。"""
        if self.approvals is not None:
            # 等待审批的工作线程必须立刻得到 deny，而不是等到超时
            self.approvals.cancel_run(run_id, reason="cancelled")
        handle = self._by_run.get(run_id)
        if handle is None:
            return
        agent = handle.agent
        try:
            agent.interrupt("用户请求取消")
        except Exception:  # noqa: BLE001
            logger.exception("interrupt 失败 run_id=%s", run_id)
        subagents = list(getattr(agent, "_active_subagents", []) or [])
        if not subagents:
            return  # 没有子 Agent 时不为尽力而为的中断导入 Hermes 内部模块
        try:
            # 陷阱 #3：必须先引导 sys.path/HERMES_HOME 再导入 Hermes 顶层模块
            from backend.runtime.hermes.paths import ensure_hermes_environment

            ensure_hermes_environment(self.hermes_home)
            from tools.delegate_tool import interrupt_subagent  # noqa: PLC0415

            for sid in subagents:
                interrupt_subagent(sid)
        except Exception:  # noqa: BLE001  子Agent中断为尽力而为
            pass

    async def aclose(self) -> None:
        self._closed = True
        self._cache.clear()
        self._by_run.clear()
        if self.approvals is not None:
            self.approvals.close()
        # 取消事件消费者后，Hermes 同步线程仍可能调用工具，保留注册直到线程退出。
        if not self._executions:
            self._project_tools.close()

    # ---- 真实 Hermes 工厂（仅 startup 后存在） -------------------------------------

    def _default_agent_factory(self, request: RuntimeRequest, profile: dict[str, Any]) -> Any:
        from backend.runtime.hermes.agent_factory import build_agent

        return build_agent(request, profile, hermes_home=self.hermes_home, models=self.models)

    def _default_runner(self, run_conversation: Callable) -> Callable:
        def _run(agent, request, on_delta, on_reasoning, on_step) -> dict:
            agent.stream_delta_callback = on_delta
            agent.reasoning_callback = on_reasoning
            agent.step_callback = on_step
            # 人格/记忆/附件是每轮易变的上下文：走 ephemeral_system_prompt 与
            # 合成 user message，绝不写进会持久化的 system_message。
            combined_system = "\n\n".join(
                part.strip() for part in (request.system_context, request.persona_context) if part.strip()
            )
            agent.ephemeral_system_prompt = combined_system or None
            user_message = request.text
            if request.context_prefix.strip():
                user_message = f"{request.context_prefix.strip()}\n\n{request.text}"
            cwd_token = None
            try:
                # 会话连续性由 agent 绑定的 SessionDB（state.db）提供；
                # UI 投影历史不得在此拼接（架构 §5.1：conversations 仅是投影）。
                run_kwargs = {}
                if request.context.source == "superagent":
                    from agent.runtime_cwd import set_session_cwd
                    from tools.terminal_tool import resolve_task_overrides

                    session_id = request.context.session_id
                    workspace = resolve_task_overrides(session_id).get("cwd")
                    if not workspace or not Path(workspace).is_dir():
                        raise ValueError("编码会话缺少可用的任务工作区")
                    # The executor's private Context carries the CWD to prompt
                    # builders. The same task ID selects the file/terminal CWD.
                    cwd_token = set_session_cwd(str(workspace))
                    run_kwargs["task_id"] = session_id
                return run_conversation(
                    agent,
                    user_message,
                    system_message=None,
                    persist_user_message=request.persist_user_message or request.text,
                    **run_kwargs,
                )
            finally:
                if cwd_token is not None:
                    cwd_token.var.reset(cwd_token)
                agent.stream_delta_callback = None
                agent.reasoning_callback = None
                agent.step_callback = None

        return _run


def _program_file_roots() -> tuple[str, ...]:
    """Windows 系统程序目录：按绝对路径调用已安装工具是正常用法，不算离开工作区。"""
    names = ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")
    return tuple(root for root in (os.environ.get(name) for name in names) if root)


def _session_workspace(ctx: ExecutionContext) -> str | None:
    """会话的终端工作目录，与内核的解析顺序一致：会话覆盖 → 会话 cd 记录 → 配置默认。

    Web 会话没有会话级覆盖，落到进程默认目录（TERMINAL_CWD 或进程 cwd）。
    解析失败返回 None：分类器把 None 视为「没有已知工作区」，任何绝对路径都需要确认。
    """
    try:
        from agent.runtime_cwd import resolve_agent_cwd
        from tools.terminal_tool import get_session_cwd, resolve_task_overrides

        workspace = (resolve_task_overrides(ctx.session_id).get("cwd")
                     or get_session_cwd(ctx.session_id)
                     or resolve_agent_cwd())
    except Exception:  # noqa: BLE001  解析失败不能让 run 失效；由边界守卫按最严情况处理
        logger.exception("解析会话工作区失败 session=%s", ctx.session_id)
        return None
    return str(workspace) if workspace else None

def _safe_result(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {"final_response": str(result)}
    return {
        "final_response": str(result.get("final_response", "")),
        "completed": bool(result.get("completed", True)),
    }


def _safe_tools(prev_tools: Any) -> list[str]:
    try:
        names = []
        for t in prev_tools or []:
            name = t.get("name") if isinstance(t, dict) else getattr(t, "name", None)
            if name:
                names.append(str(name))
        return names
    except Exception:  # noqa: BLE001
        return []
