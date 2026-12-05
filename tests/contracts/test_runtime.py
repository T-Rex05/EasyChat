"""Runtime Seam 契约测试：Protocol 符合性、事件桥接、缓存隔离、ContextVar传播、取消。"""
from __future__ import annotations

import asyncio
import contextvars
import inspect
import subprocess
import threading
from types import SimpleNamespace

import pytest

from backend.runtime.contracts import ExecutionRuntime, RuntimeRequest
from backend.runtime.hermes.adapter import HermesRuntimeAdapter
from backend.shared.context import ExecutionContext, Principal
from tests.support.rig import FakeRuntime


def _ctx(run_id="run_" + "a" * 32, session_id="sess_" + "b" * 32, user_id=7,
         source="chat", model_profile_id="mp1", policy_revision=1, perm_revision=3):
    return ExecutionContext(
        run_id=run_id, session_id=session_id,
        principal=Principal(user_id=user_id, role="user", permission_revision=perm_revision),
        source=source, channel_account_id=None,
        model_profile_id=model_profile_id, policy_revision=policy_revision,
    )


def _req(**kw):
    return RuntimeRequest(
        context=kw.get("ctx", _ctx()),
        text="你好",
        attachment_ids=(),
        system_context="",
        allowed_tools=kw.get("allowed_tools", frozenset({"web"})),
        skill_versions=kw.get("skill_versions", ()),
    )


# ---- Protocol 符合性 --------------------------------------------------------------


def test_fake_runtime_satisfies_protocol():
    """FakeRuntime 与 HermesRuntimeAdapter 均满足 ExecutionRuntime 结构契约。"""
    fake = FakeRuntime()
    for name in ("execute", "cancel", "aclose"):
        assert hasattr(fake, name)
        assert hasattr(HermesRuntimeAdapter, name)
    sig = inspect.signature(ExecutionRuntime.execute)
    assert "request" in sig.parameters


# ---- 事件桥接 ----------------------------------------------------------------------


class StubAgent:
    """无行为的agent替身；session_*计数器供usage桥测试。"""

    def __init__(self):
        for attr in ("session_input_tokens", "session_output_tokens", "session_total_tokens",
                     "session_cache_read_tokens", "session_cache_write_tokens",
                     "session_reasoning_tokens", "session_api_calls"):
            setattr(self, attr, 0)
        self.interrupt_calls: list[str] = []

    def interrupt(self, message: str):
        self.interrupt_calls.append(message)


def _adapter(**kw):
    return HermesRuntimeAdapter(
        hermes_home=kw.pop("hermes_home", __import__("pathlib").Path(".") / "unused"),
        agent_factory=lambda req, profile: StubAgent(),
        runner=kw.pop("runner", None),
        usage=kw.pop("usage", None),
        **kw,
    )


async def test_project_tools_rebind_after_runtime_close(tmp_path):
    from langchain_core.tools import tool
    from backend.runtime.contracts import ALWAYS_AVAILABLE_TOOLSET

    def marker(label):
        @tool
        def app_marker() -> str:
            """Return the active test application's marker."""
            return label

        app_marker._toolset = ALWAYS_AVAILABLE_TOOLSET
        return app_marker

    first = _adapter(hermes_home=tmp_path / "first", runner=lambda *args: {})
    second = _adapter(hermes_home=tmp_path / "second", runner=lambda *args: {})
    try:
        await first.startup()
        from model_tools import get_tool_definitions, handle_function_call

        def visible_tools():
            definitions = get_tool_definitions(enabled_toolsets=[ALWAYS_AVAILABLE_TOOLSET], quiet_mode=True)
            return [item["function"]["name"] for item in definitions]

        first.register_extra_tools([marker("first")])
        names = visible_tools()
        assert "app_marker" in names
        assert handle_function_call("app_marker", {}, enabled_tools=names) == "first"
        await first.aclose()
        await second.startup()
        assert "app_marker" not in visible_tools()
        second.register_extra_tools([marker("second")])
        await first.aclose()
        names = visible_tools()
        assert "app_marker" in names
        assert handle_function_call("app_marker", {}, enabled_tools=names) == "second"
    finally:
        await second.aclose()
        await first.aclose()


async def test_live_hermes_runtime_keeps_its_process_home(tmp_path, monkeypatch):
    import os

    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    first = _adapter(hermes_home=tmp_path / "first", runner=lambda *args: {})
    other = _adapter(hermes_home=tmp_path / "other", runner=lambda *args: {})
    try:
        await first.startup()
        with pytest.raises(RuntimeError, match="Hermes"):
            await other.startup()
        assert os.environ["HERMES_HOME"] == str(first.hermes_home)
    finally:
        await other.aclose()
        await first.aclose()


def test_cancelled_consumer_keeps_host_until_sync_conversation_finishes(tmp_path):
    entered = threading.Event()
    release = threading.Event()

    def runner(*args):
        entered.set()
        release.wait(timeout=20)
        return {}

    async def shutdown_during_run():
        first = _adapter(hermes_home=tmp_path / "running", runner=runner)
        other = _adapter(hermes_home=tmp_path / "other", runner=runner)

        async def consume():
            return [event async for event in first.execute(_req())]

        try:
            await first.startup()
            task = asyncio.create_task(consume())
            assert await asyncio.to_thread(entered.wait, 20)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await first.aclose()
            with pytest.raises(RuntimeError, match="Hermes"):
                await other.startup()
        finally:
            release.set()
            await first.aclose()
            await other.aclose()

    asyncio.run(shutdown_during_run())
    # asyncio.run joins the executor; a fresh lifespan can now claim this process.
    later = _adapter(hermes_home=tmp_path / "later", runner=runner)
    try:
        asyncio.run(later.startup())
    finally:
        asyncio.run(later.aclose())


def test_execute_bridges_events_to_completed(tmp_path):
    async def scenario():
        def runner(agent, request, on_delta, on_reasoning, on_step):
            on_delta("你")
            on_delta("好")
            on_reasoning("思考片段")
            on_step(1, [{"name": "web_search"}])
            agent.session_total_tokens = 150
            agent.session_input_tokens = 100
            agent.session_output_tokens = 50
            agent.session_api_calls = 1
            return {"final_response": "你好！", "completed": True}

        adapter = _adapter(hermes_home=tmp_path, runner=runner)
        adapter._started = True
        events = []
        async for event in adapter.execute(_req()):
            events.append(event)
        kinds = [e.kind for e in events]
        assert kinds[0] == "token"
        assert kinds[-1] == "completed"
        token_texts = "".join(e.payload["text"] for e in events if e.kind == "token")
        assert token_texts == "你好"
        assert await adapter.aclose() is None

    asyncio.run(scenario())


def test_execute_failed_runner_yields_failed_event(tmp_path):
    async def scenario():
        def runner(agent, request, on_delta, on_reasoning, on_step):
            raise RuntimeError("模型连接失败")

        adapter = _adapter(hermes_home=tmp_path, runner=runner)
        adapter._started = True
        events = [e async for e in adapter.execute(_req())]
        assert events[-1].kind == "failed"
        assert "模型连接失败" in events[-1].payload["error"]

    asyncio.run(scenario())


@pytest.mark.parametrize("failing_step", ["callback", "interactive"])
async def test_unattended_run_requires_approval_setup(tmp_path, monkeypatch, failing_step):
    calls = []
    installed = []
    adapter = _adapter(hermes_home=tmp_path / "hermes", runner=lambda *args: calls.append("run"))
    try:
        await adapter.startup()
        from tools import approval, terminal_tool

        def set_callback(callback):
            if failing_step == "callback" and callback is not None:
                raise RuntimeError("approval unavailable")
            installed.append(callback is not None)

        def fail_interactive(interactive):
            raise RuntimeError("approval unavailable")

        monkeypatch.setattr(terminal_tool, "set_approval_callback", set_callback)
        monkeypatch.setattr(approval, "set_hermes_interactive_context", fail_interactive)
        events = [event async for event in adapter.execute(_req())]
        assert calls == []
        assert [event.kind for event in events] == ["failed"]
        assert "approval unavailable" in events[0].payload["error"]
        assert installed == ([True, False] if failing_step == "interactive" else [])
    finally:
        await adapter.aclose()


def test_execute_after_close_rejected(tmp_path):
    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=lambda *a: {})
        await adapter.aclose()
        with pytest.raises(RuntimeError):
            async for _ in adapter.execute(_req()):
                pass

    asyncio.run(scenario())


# ---- 缓存隔离 ------------------------------------------------------------------------


def test_cache_key_isolates_owner_model_policy_skills(tmp_path):
    adapter = _adapter(hermes_home=tmp_path)
    base = adapter._cache_key(_req())
    same = adapter._cache_key(_req())
    assert base == same  # 相同维度复用

    different_owner = adapter._cache_key(_req(ctx=_ctx(user_id=8)))
    different_session = adapter._cache_key(_req(ctx=_ctx(session_id="sess_" + "c" * 32)))
    different_model = adapter._cache_key(_req(ctx=_ctx(model_profile_id="mp2")))
    different_policy = adapter._cache_key(_req(ctx=_ctx(policy_revision=2)))
    different_perms = adapter._cache_key(_req(ctx=_ctx(perm_revision=4)))
    different_tools = adapter._cache_key(_req(allowed_tools=frozenset({"terminal"})))
    different_skills = adapter._cache_key(_req(skill_versions=(("skill-a", "v2"),)))
    for other in (different_owner, different_session, different_model, different_policy,
                  different_perms, different_tools, different_skills):
        assert other != base


def test_lru_bounds_and_active_not_evicted(tmp_path):
    """缓存有界；正在执行的实例不被LRU回收。"""
    gate = threading.Event()

    def runner(agent, request, on_delta, on_reasoning, on_step):
        gate.wait(timeout=10)  # 模拟长执行
        return {"final_response": "x", "completed": True}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=runner, cache_size=2)
        adapter._started = True

        req1 = _req(ctx=_ctx(run_id="run_" + "1" * 32, session_id="sess_" + "1" * 32, user_id=1))
        task = asyncio.ensure_future(adapter.execute(req1).__anext__())
        await asyncio.sleep(0.05)
        handle1_key = next(iter(adapter._cache.keys()))
        assert adapter._cache[handle1_key].running is True

        # 再塞两个请求挤缓存：运行中的 handle1 不被逐出
        for uid in (2, 3):
            r = _req(ctx=_ctx(run_id="run_" + str(uid) * 32, session_id="sess_" + str(uid) * 32, user_id=uid))
            agen = adapter.execute(r)
            try:
                await asyncio.wait_for(agen.__anext__(), timeout=15)
            finally:
                await agen.aclose()
        assert handle1_key in adapter._cache
        gate.set()
        await task
        await adapter.aclose()

    asyncio.run(scenario())


# ---- ContextVar 传播 ----------------------------------------------------------------


def test_contextvar_propagates_to_worker_and_does_not_leak(tmp_path):
    var = contextvars.ContextVar("probe", default=None)

    async def scenario():
        seen = {}

        def runner(agent, request, on_delta, on_reasoning, on_step):
            seen["value"] = var.get()
            return {"final_response": "", "completed": True}

        adapter = _adapter(hermes_home=tmp_path, runner=runner)
        adapter._started = True
        token = var.set("hello-worker")
        try:
            async for _ in adapter.execute(_req()):
                pass
        finally:
            var.reset(token)
        assert seen["value"] == "hello-worker"  # 工作线程可见
        assert var.get() is None  # 调用方上下文未被污染（copy_context 语义）
        await adapter.aclose()

    asyncio.run(scenario())


# ---- 取消 ------------------------------------------------------------------------


def test_cancel_invokes_cooperative_interrupt(tmp_path):
    """取消走 agent.interrupt 协作机制（不用 asyncio cancel 强杀）。"""
    release = threading.Event()

    def runner(agent, request, on_delta, on_reasoning, on_step):
        release.wait(timeout=10)
        return {"final_response": "", "completed": True}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=runner)
        adapter._started = True
        run_id = "run_" + "d" * 32
        task = asyncio.ensure_future(adapter.execute(_req(ctx=_ctx(run_id=run_id))).__anext__())
        await asyncio.sleep(0.05)
        await adapter.cancel(run_id)
        handle = next(iter(adapter._by_run.values()))
        assert handle.agent.interrupt_calls == ["用户请求取消"]
        release.set()
        await task
        await adapter.aclose()

    asyncio.run(scenario())


def test_cancel_unknown_run_is_noop(tmp_path):
    async def scenario():
        adapter = _adapter(hermes_home=tmp_path)
        adapter._started = True
        await adapter.cancel("run_" + "0" * 32)  # 不抛错
        await adapter.aclose()

    asyncio.run(scenario())


# ---- usage 桥接 ------------------------------------------------------------------------


def test_usage_bridge_records_delta_once(tmp_path):
    from backend.modules.usage.api import UsageService
    from backend.platform.sqlite import Database
    from datetime import datetime, timezone

    db = Database(tmp_path / "app.db")
    db.migrate()
    clock_now = {"t": datetime(2026, 1, 5, 2, 0, tzinfo=timezone.utc)}
    usage = UsageService(db, clock=lambda: clock_now["t"])

    def runner(agent, request, on_delta, on_reasoning, on_step):
        agent.session_total_tokens = 150
        agent.session_input_tokens = 100
        agent.session_output_tokens = 50
        agent.session_api_calls = 2
        return {"final_response": "ok", "completed": True}

    adapter = _adapter(hermes_home=tmp_path, runner=runner, usage=usage)
    adapter._started = True

    async def scenario():
        events = [e async for e in adapter.execute(_req(ctx=_ctx(user_id=7)))]
        assert events[-1].kind == "completed"
        assert events[-1].payload["api_calls"] == 2

    asyncio.run(scenario())

    from backend.shared.context import Principal

    admin = Principal(user_id=1, role="super_admin", permission_revision=0)
    calls = usage.list_calls(admin, owner_id=7)
    assert len(calls) == 1
    row = calls[0]
    assert row["total_tokens"] == 150
    assert row["prompt_tokens"] == 100
    assert row["completion_tokens"] == 50
    db.close()


def test_easychat_prompt_isolation_and_coding_workspace(tmp_path, monkeypatch):
    from agent.coding_context import coding_system_prompt_parts
    from agent.conversation_loop import _stored_prompt_matches_runtime
    from agent.system_prompt import build_system_prompt
    from agent.runtime_cwd import resolve_context_cwd
    from backend.runtime.hermes.agent_factory import build_agent
    import run_agent
    import hermes_state

    server = tmp_path / "server"
    work = tmp_path / "task"
    for path in (server, work):
        path.mkdir()
        subprocess.run(["git", "init", "-q", "-b", f"{path.name}-branch", str(path)], check=True)
        (path / "AGENTS.md").write_text(f"private instructions of {path.name}", encoding="utf-8")
    monkeypatch.chdir(server)
    monkeypatch.setenv("TERMINAL_CWD", str(server))
    monkeypatch.setenv("HERMES_HOME", str(server / "hermes"))
    monkeypatch.setattr(hermes_state, "SessionDB", lambda: None)
    monkeypatch.setattr(run_agent, "AIAgent", lambda **kw: SimpleNamespace(
        **kw, valid_tool_names={"lookup"}, _tool_use_enforcement=False,
        model="local-test", provider="test", load_soul_identity=False,
        _memory_store=None, _memory_manager=None, pass_session_id=False,
        _emit_status=lambda message: None,
    ))
    adapter = HermesRuntimeAdapter(hermes_home=server / "hermes")
    chat_req = _req()
    code_req = _req(ctx=_ctx(source="superagent"))
    adapter.prepare_session_workspace(code_req.context.session_id, str(work))
    try:
        observed = []

        def probe(agent, text, **kwargs):
            observed.append((agent.platform, agent.skip_context_files, resolve_context_cwd(), kwargs,
                             build_system_prompt(agent)))
            return {}

        run = adapter._default_runner(probe)
        for req in (chat_req, code_req, chat_req):
            agent = build_agent(req, {}, hermes_home=adapter.hermes_home)
            run(agent, req, None, None, None)
        ordinary, coding, again = observed
        assert ordinary == again
        assert "server-branch" not in ordinary[4]
        assert "task-branch" in coding[4]
        assert str(server) not in ordinary[4]
        assert "private instructions of server" not in ordinary[4]
        assert "private instructions of task" in coding[4]
        assert "private instructions of server" not in coding[4]
        assert ordinary[0:2] == ("easychat", True)
        assert coding[:3] == ("easychat-coding", False, work)
        assert coding[3]["task_id"] == code_req.context.session_id
        assert adapter._cache_key(chat_req) != adapter._cache_key(code_req)
        for mode in ("auto", "on"):
            assert not any(coding_system_prompt_parts(
                platform=ordinary[0], cwd=server, config={"agent": {"coding_context": mode}},
            ))
        assert any(coding_system_prompt_parts(platform=coding[0], cwd=work))
        assert not _stored_prompt_matches_runtime(
            SimpleNamespace(platform=ordinary[0]), "legacy project instructions without platform marker",
        )
    finally:
        adapter.release_session_workspace(code_req.context.session_id)


def test_adopting_legacy_compression_child_preserves_history_and_rejects_host_prompt():
    from agent.conversation_compression import _adopt_live_compression_child

    history = [{"role": "user", "content": "我叫小明"}, {"role": "assistant", "content": "你好，小明"}]

    class ChildSessions:
        def find_live_compression_child(self, parent_id):
            return {"id": "child", "system_prompt": "Legacy server checkout and branch"}

        def get_messages_as_conversation(self, session_id):
            return list(history)

    agent = SimpleNamespace(
        platform="easychat", context_compressor=None, _memory_manager=None,
        _cached_system_prompt="old parent", _cached_system_prompt_static="old prefix",
    )
    recovered = contextvars.copy_context().run(
        _adopt_live_compression_child, agent, ChildSessions(), "parent",
    )
    assert recovered == history
    assert agent.session_id == "child"
    assert agent._cached_system_prompt is None and agent._cached_system_prompt_static is None


# ---- 命令审批闸门 / 审批作用域 / 工作区边界 ------------------------------------------


async def _wait_pending(broker, timeout: float = 10.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while broker.pending_count() == 0:
        assert asyncio.get_running_loop().time() < deadline, "审批请求未进入待决议状态"
        await asyncio.sleep(0.01)


async def _wait_for(seen: dict, key: str, timeout: float = 10.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while key not in seen:
        assert asyncio.get_running_loop().time() < deadline, f"工作线程未在预期时间内写入 {key}"
        await asyncio.sleep(0.01)
    return seen[key]


def _callback_runner(seen: dict, *, command: str = "git push --force"):
    """在 run 的工作线程里取审批回调并调用（有人值守时会阻塞到决议）。"""
    def runner(agent, request, on_delta, on_reasoning, on_step):
        from tools import terminal_tool
        from tools.approval import get_current_session_key

        seen["session_key"] = get_current_session_key()
        seen["choice"] = terminal_tool._get_approval_callback()(command, "需要确认的命令")
        return {"final_response": "", "completed": True}

    return runner


def test_unattended_run_denies_approval_and_scopes_session_key_per_run(tmp_path):
    from backend.runtime.approvals import ApprovalBroker

    broker = ApprovalBroker(timeout_seconds=30)
    seen = {}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen), approvals=broker)
        adapter._started = True
        try:
            events = [event async for event in adapter.execute(_req(ctx=_ctx(source="wechat")))]
            assert [event.kind for event in events] == ["completed"]
        finally:
            await adapter.aclose()

    asyncio.run(scenario())
    assert seen["choice"] == "deny"                 # 无人值守：即使有审批闸门也拒绝
    assert broker.pending_count() == 0              # 且不产生待办
    assert seen["session_key"] == "easychat:run_" + "a" * 32   # 「本会话允许」不会串到别的 run


def test_attended_web_run_waits_for_owner_decision(tmp_path):
    from backend.runtime.approvals import EVENT_REQUESTED, EVENT_RESOLVED, ApprovalBroker

    broker = ApprovalBroker(timeout_seconds=30)
    seen = {}
    events = []                                     # 定义在 scenario() 外，run 结束后还要断言

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen), approvals=broker)
        adapter._started = True

        async def consume():
            async for event in adapter.execute(_req(ctx=_ctx(source="web"))):
                events.append(event)

        consumer = asyncio.ensure_future(consume())
        try:
            await _wait_pending(broker)
            request = broker.pending_for_session(7, "sess_" + "b" * 32)
            assert request.command == "git push --force"
            broker.resolve(owner_id=7, approval_id=request.approval_id, decision="allow-once")
            await consumer
        finally:
            broker.close()
            await adapter.aclose()

    asyncio.run(scenario())
    assert seen["choice"] == "once"
    assert [event.kind for event in events] == [EVENT_REQUESTED, EVENT_RESOLVED, "completed"]
    requested = events[0].payload
    assert requested["approval_id"] and requested["run_id"] == "run_" + "a" * 32
    assert events[1].payload["decision"] == "allow-once"


def test_attended_run_without_approval_channel_is_denied(tmp_path):
    seen = {}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen))   # approvals=None：默认部署
        adapter._started = True
        try:
            events = [event async for event in adapter.execute(_req(ctx=_ctx(source="web")))]
            assert [event.kind for event in events] == ["completed"]
        finally:
            await adapter.aclose()

    asyncio.run(scenario())
    assert seen["choice"] == "deny"


def test_approval_timeout_denies_and_reports_reason(tmp_path):
    from backend.runtime.approvals import EVENT_REQUESTED, EVENT_RESOLVED, ApprovalBroker

    broker = ApprovalBroker(timeout_seconds=0.05)
    seen = {}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen), approvals=broker)
        adapter._started = True
        try:
            events = [event async for event in adapter.execute(_req(ctx=_ctx(source="web")))]
            assert [event.kind for event in events] == [EVENT_REQUESTED, EVENT_RESOLVED, "completed"]
            assert events[1].payload["reason"] == "timeout"
        finally:
            await adapter.aclose()

    asyncio.run(scenario())
    assert seen["choice"] == "deny"


def test_cancel_releases_pending_approval_as_deny(tmp_path):
    from backend.runtime.approvals import ApprovalBroker

    broker = ApprovalBroker(timeout_seconds=30)
    run_id = "run_" + "e" * 32
    seen = {}

    async def scenario():
        adapter = _adapter(hermes_home=tmp_path, runner=_callback_runner(seen), approvals=broker)
        adapter._started = True
        try:
            first = asyncio.ensure_future(
                adapter.execute(_req(ctx=_ctx(run_id=run_id, source="web"))).__anext__())  # Web 来源才会等待决议
            await _wait_pending(broker)
            await adapter.cancel(run_id)
            await first                                  # 第一帧是 approval_requested
            assert await _wait_for(seen, "choice") == "deny"
            assert broker.pending_count() == 0
        finally:
            broker.close()
            await adapter.aclose()

    asyncio.run(scenario())


async def test_unattended_run_blocks_commands_that_leave_the_workspace(tmp_path):
    verdicts = {}

    def runner(agent, request, on_delta, on_reasoning, on_step):
        from tools import terminal_tool

        verdicts["clean"] = terminal_tool._check_all_guards("git status --porcelain", "local")
        verdicts["escape"] = terminal_tool._check_all_guards("cd ..", "local")
        verdicts["container"] = terminal_tool._check_all_guards("cd ..", "docker")
        return {"final_response": "", "completed": True}

    adapter = _adapter(hermes_home=tmp_path / "hermes", runner=runner)
    try:
        await adapter.startup()                         # 真实启动：安装边界守卫
        events = [event async for event in adapter.execute(_req(ctx=_ctx(source="wechat")))]
        assert [event.kind for event in events] == ["completed"]
    finally:
        await adapter.aclose()
    assert verdicts["clean"]["approved"] is True
    assert verdicts["escape"]["approved"] is False and "BLOCKED" in verdicts["escape"]["message"]
    assert verdicts["container"]["approved"] is True


async def test_boundary_guard_can_be_disabled_per_runtime(tmp_path):
    verdicts = {}

    def runner(agent, request, on_delta, on_reasoning, on_step):
        from tools import terminal_tool

        verdicts["escape"] = terminal_tool._check_all_guards("cd ..", "local")
        return {"final_response": "", "completed": True}

    adapter = _adapter(hermes_home=tmp_path / "hermes", runner=runner, boundary_enforced=False)
    try:
        await adapter.startup()
        events = [event async for event in adapter.execute(_req(ctx=_ctx(source="wechat")))]
        assert [event.kind for event in events] == ["completed"]
    finally:
        await adapter.aclose()
    assert verdicts["escape"]["approved"] is True       # 未绑定策略：守卫放行
