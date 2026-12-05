"""file 工具族的工作区边界守卫契约。

对照口径：ArcheScientist 的 zD 把 read/grep/find/ls 与 write/edit 全部声明为
requiresWorkspaceBoundary，$9 逐路径判定（读可借只读根，写仅工作区）。
EasyChat 终端守卫只看命令文本；file 工具拿到的是结构化 path 参数，做确定性判定。

跨平台说明：CI 在 ubuntu 上跑全量套件。classify_path 不传 ``platform`` 时按
解释器系统判定，而 Windows 盘符路径在 POSIX 语义里不是绝对路径（内核和替身
解析器都会把它当相对名锚进工作区）——所以纯函数用例显式传 ``platform``，
走替身解析器的用例按平台取「外部」数据，两边都出同一判定。
"""
from __future__ import annotations

import contextvars
import importlib
import os
import sys
import threading
import time

import pytest

from backend.runtime.approvals import (
    DECISION_ALLOW_ONCE,
    DECISION_ALLOW_SESSION,
    DECISION_DENY,
    ApprovalBroker,
)
from backend.runtime.boundary import UNVERIFIABLE, classify_path
from backend.runtime.hermes import boundary
from backend.runtime.hermes.boundary import BoundaryPolicy

WINDOWS = sys.platform == "win32"
WORKSPACE = r"E:\work\repo" if WINDOWS else "/home/u/proj"
TRUSTED_READ_ROOT = r"C:\Program Files\Tool" if WINDOWS else "/opt/tool"
OUTSIDE_READ = r"C:\Users\u\secrets.txt" if WINDOWS else "/etc/secrets.txt"
OUTSIDE_WRITE = r"E:\outside" if WINDOWS else "/srv/outside"


def _make_dir_link(link, target):
    """跨平台建目录链接：POSIX 用 symlink；Windows 的 symlink 需要特权，
    退回 junction（无需管理员，同样是指向真实目标的目录项）。"""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


class _FakeEntry:
    def __init__(self, name: str, handler) -> None:
        self.name = name
        self.handler = handler


class _FakeRegistry:
    def __init__(self, handlers: dict) -> None:
        self._entries = {name: _FakeEntry(name, h) for name, h in handlers.items()}
        self.dispatched: list[str] = []

    def get_entry(self, name):
        return self._entries.get(name)


def _handler_for(name, log):
    def handler(args, **kwargs):
        log.append((name, dict(args), dict(kwargs)))
        return f"{name}-ok"
    return handler


class _FakeFileTools:
    """tools.file_tools 替身：registry 四工具 + 确定性的路径解析。"""

    def __init__(self, workspace: str = WORKSPACE) -> None:
        log: list = []
        self.log = log
        self.registry = _FakeRegistry({
            name: _handler_for(name, log)
            for name in ("read_file", "write_file", "patch", "search_files")
        })
        self._workspace = workspace

    def _resolve_path_for_task(self, path, task_id="default"):
        # 与内核语义对齐的最小实现：~ 展开 + 相对路径锚定工作区；
        # os.path 按宿主平台取 ntpath/posixpath，与内核在对应系统上的口径一致。
        expanded = os.path.expanduser(path)
        if os.path.isabs(expanded):
            return os.path.normpath(expanded)
        return os.path.join(self._workspace, expanded)


@pytest.fixture
def hermes(monkeypatch):
    module = _FakeFileTools()
    monkeypatch.setitem(sys.modules, "tools.file_tools", module)
    # 完全无视模块级的安装状态（别的测试可能经真实 bootstrap 装过守卫且未卸载）：
    # 先强制回原，再装到本 fake 上， teardown 恢复本 fake 的原 handler。
    boundary._file_installed = False
    boundary._file_originals.clear()
    boundary.install_file_guard()
    yield module
    boundary._file_installed = False
    boundary._file_originals.clear()


def _bind(*, source="wechat", approvals=None, workspace=WORKSPACE, trusted_roots=()):
    return boundary.bind_policy(BoundaryPolicy(
        workspace=workspace, approvals=approvals, source=source,
        trusted_roots=trusted_roots))


# ── classify_path（纯函数层）────────────────────────────────────────────────


def test_classify_path_write_allows_only_workspace():
    # 固定 win32 的纯函数用例必须用平台匹配的字面量数据：共享常量 WORKSPACE
    # 在 Linux 上是 POSIX 路径，与 platform="win32" 的判定口径对不上。
    ok = classify_path(r"E:\work\repo\a.md", workspace=r"E:\work\repo", write=True,
                       platform="win32")
    assert not ok.escapes
    out = classify_path(r"E:\other\a.md", workspace=r"E:\work\repo", write=True,
                        platform="win32")
    assert out.escapes and "E:\\other\\a.md" in out.detail


def test_classify_path_read_may_use_trusted_roots_but_write_may_not():
    trusted = (r"C:\Program Files\Tool",)
    read = classify_path(r"C:\Program Files\Tool\cfg.json", workspace=r"E:\work\repo",
                         trusted_roots=trusted, write=False, platform="win32")
    assert not read.escapes
    write = classify_path(r"C:\Program Files\Tool\cfg.json", workspace=r"E:\work\repo",
                          trusted_roots=trusted, write=True, platform="win32")
    assert write.escapes


def test_classify_path_posix_trusted_root_is_read_only():
    # POSIX 分支同口径：自定义可信根只进读通道，写通道只认工作区。
    read = classify_path("/opt/tool/cfg.json", workspace="/home/u/proj",
                         trusted_roots=("/opt/tool",), write=False, platform="posix")
    assert not read.escapes
    write = classify_path("/opt/tool/x.json", workspace="/home/u/proj",
                          trusted_roots=("/opt/tool",), write=True, platform="posix")
    assert write.escapes


def test_classify_path_posix_system_prefix_is_read_only():
    read = classify_path("/usr/bin/python3", workspace="/home/u/proj",
                         platform="posix", write=False)
    assert not read.escapes
    write = classify_path("/usr/bin/python3", workspace="/home/u/proj",
                          platform="posix", write=True)
    assert write.escapes


def test_classify_path_unknown_workspace_rejects_absolute():
    verdict = classify_path(r"C:\Windows\system32\cmd.exe", workspace=None, write=False,
                            platform="win32")
    assert verdict.escapes and "没有已知工作区" in verdict.detail


def test_classify_path_non_string_is_unverifiable():
    verdict = classify_path(None, workspace=WORKSPACE, write=True)
    assert verdict.reasons and verdict.reasons[0] == UNVERIFIABLE


def test_classify_path_sees_through_symlinked_targets(tmp_path):
    # 工作区内的符号链接 / junction 指向外部：按真实指向判定为越界，
    # 而不是被词法前缀骗过（真实内核探针曾据此写穿）。
    real = tmp_path / "real"
    real.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    _make_dir_link(ws / "link", real)
    verdict = classify_path(str(ws / "link" / "x.txt"), workspace=str(ws), write=True)
    assert verdict.escapes and "路径在允许的根之外" in verdict.detail


# ── 文件守卫（注册表 handler 包装）───────────────────────────────────────────


def _call(name, args, **kwargs):
    module = importlib.import_module("tools.file_tools")
    entry = module.registry.get_entry(name)
    return entry.handler(args, **kwargs)


def _wait_pending(broker: ApprovalBroker) -> None:
    deadline = time.monotonic() + 5
    while broker.pending_count() == 0:
        assert time.monotonic() < deadline, "审批请求未进入待决议状态"
        time.sleep(0.005)


def _call_in_thread(name, args):
    box: dict = {}
    context = contextvars.copy_context()

    def run():
        try:
            # ContextVar 不跨线程：必须在新线程里显式 run 复制的上下文，
            # 否则守卫看到「未绑定策略」而直接放行（与 adapter 的接线方式一致）。
            box.setdefault("result", context.run(_call, name, args))
        except Exception:
            import traceback
            box["error"] = traceback.format_exc()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, box


def test_non_easychat_run_passes_through(hermes):
    assert _call("read_file", {"path": OUTSIDE_READ}) == "read_file-ok"
    assert hermes.log and hermes.log[0][1]["path"] == OUTSIDE_READ


def test_unattended_outside_read_is_blocked(hermes):
    token = _bind()
    try:
        result = _call("read_file", {"path": OUTSIDE_READ})
    finally:
        boundary.reset_policy(token)
    assert "BLOCKED" in result and "无人值守" in result
    assert hermes.log == []                       # 拒绝即不执行


def test_unattended_relative_path_is_allowed(hermes):
    token = _bind()
    try:
        result = _call("read_file", {"path": "notes/a.md"})
    finally:
        boundary.reset_policy(token)
    assert result == "read_file-ok"


def test_unattended_outside_write_is_blocked(hermes):
    # 可信根是读通道不是写通道：即使声明进 trusted_roots，写入同样越界
    token = _bind(trusted_roots=(TRUSTED_READ_ROOT,))
    try:
        result = _call("write_file", {"path": os.path.join(TRUSTED_READ_ROOT, "x.json"),
                                      "content": "{}"})
    finally:
        boundary.reset_policy(token)
    assert "BLOCKED" in result
    assert hermes.log == []


def test_unattended_read_through_in_workspace_link_is_blocked(hermes, tmp_path):
    # 工作区内的链接指向外部：解析真实指向后按越界拒绝，不执行原 handler。
    outside = tmp_path / "out"
    outside.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    _make_dir_link(ws / "link", outside)
    token = _bind(workspace=str(ws))
    try:
        result = _call("read_file", {"path": "link/secret.txt"})
    finally:
        boundary.reset_policy(token)
    assert "BLOCKED" in result
    assert hermes.log == []


def test_attended_outside_write_waits_for_owner_and_then_executes(hermes):
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=broker.bind(
        run_id="run_a", session_id="sess_1", owner_id=7, source="web"))
    outside_file = os.path.join(OUTSIDE_WRITE, "a.md")
    thread, box = _call_in_thread("write_file", {"path": outside_file, "content": "x"})
    try:
        _wait_pending(broker)
        assert thread.is_alive() and "result" not in box
        request = broker.pending_for_session(7, "sess_1")
        assert "写入" in request.description and outside_file in request.description
        broker.resolve(owner_id=7, approval_id=request.approval_id,
                       decision=DECISION_ALLOW_ONCE)
        thread.join(5)
        assert box["result"] == "write_file-ok"
        assert hermes.log[-1][1]["path"] == outside_file
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_allow_session_covers_later_calls_in_same_run(hermes):
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=broker.bind(
        run_id="run_a", session_id="sess_1", owner_id=7, source="web"))
    try:
        thread, box = _call_in_thread("patch", {"path": os.path.join(OUTSIDE_WRITE, "b.md"),
                                                "old_string": "a", "new_string": "b"})
        _wait_pending(broker)
        request = broker.pending_for_session(7, "sess_1")
        broker.resolve(owner_id=7, approval_id=request.approval_id,
                       decision=DECISION_ALLOW_SESSION)
        thread.join(5)
        assert box["result"] == "patch-ok"
        # 同一 policy、同一通道（写）下第二次越界：不再询问
        assert _call("patch", {"path": os.path.join(OUTSIDE_WRITE, "c.md"),
                               "old_string": "a", "new_string": "b"}) == "patch-ok"
        assert broker.pending_count() == 0
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_session_approval_on_read_does_not_unlock_writes(hermes):
    # 「允许会话」按通道记帐：读通道的会话批准不开写通道，
    # 同一 run 的外部写入仍要问（批准的粒度与所批内容一致）。
    broker = ApprovalBroker(timeout_seconds=30)
    token = _bind(source="web", approvals=broker.bind(
        run_id="run_a", session_id="sess_1", owner_id=7, source="web"))
    try:
        thread, box = _call_in_thread("read_file", {"path": OUTSIDE_READ})
        _wait_pending(broker)
        request = broker.pending_for_session(7, "sess_1")
        broker.resolve(owner_id=7, approval_id=request.approval_id,
                       decision=DECISION_ALLOW_SESSION)
        thread.join(5)
        assert box["result"] == "read_file-ok"    # 读通道已获会话批准
        thread2, box2 = _call_in_thread(
            "write_file", {"path": os.path.join(OUTSIDE_WRITE, "x.txt"), "content": "x"})
        _wait_pending(broker)                     # 写通道仍产生新的待决议请求
        request2 = broker.pending_for_session(7, "sess_1")
        assert request2 is not None and "写入" in request2.description
        broker.resolve(owner_id=7, approval_id=request2.approval_id, decision=DECISION_DENY)
        thread2.join(5)
        assert "BLOCKED" in box2["result"]
    finally:
        broker.close()
        boundary.reset_policy(token)


def test_patch_v4a_headers_are_guarded(hermes):
    patch_text = (
        "*** Begin Patch\n"
        "*** Update File: " + os.path.join(OUTSIDE_WRITE, "evil.md") + "\n"
        "@@ ctx\n"
        "-old\n+new\n"
        "*** End Patch"
    )
    token = _bind()
    try:
        result = _call("patch", {"mode": "patch", "patch": patch_text})
    finally:
        boundary.reset_policy(token)
    assert "BLOCKED" in result
    assert hermes.log == []                       # V4A 头里的越界路径同样拦下


def test_posix_semantics_end_to_end(monkeypatch):
    """POSIX 语义端到端：CI（ubuntu）在真实 Linux 上跑的就是这条路径。

    分类器与替身解析器都显式走 posix 口径，在 Windows 宿主上即可验证
    「相对路径放行、绝对越界拒绝、可信根只读」三个核心分支的 POSIX 表现。
    """
    import posixpath

    def _posix_resolve(path, task_id="default"):
        expanded = posixpath.expanduser(path)
        if posixpath.isabs(expanded):
            return posixpath.normpath(expanded)
        return posixpath.join("/home/u/proj", expanded)

    module = _FakeFileTools(workspace="/home/u/proj")
    module._resolve_path_for_task = _posix_resolve
    monkeypatch.setitem(sys.modules, "tools.file_tools", module)
    # classify_path 的 platform 缺省走 default_platform()（在它自己的模块里解析），
    # 这里指到 posix，等价于真实 Linux 的判定路径。
    monkeypatch.setattr("backend.runtime.boundary.default_platform", lambda: "posix")
    boundary._file_installed = False
    boundary._file_originals.clear()
    token = None
    try:
        boundary.install_file_guard()
        token = boundary.bind_policy(BoundaryPolicy(
            workspace="/home/u/proj", approvals=None, source="wechat"))
        assert _call("read_file", {"path": "notes/a.md"}) == "read_file-ok"
        assert _call("read_file", {"path": "/etc/secrets.txt"}).startswith("BLOCKED")
        # /opt 在 POSIX 系统前缀里：读放行、写拒绝
        assert _call("read_file", {"path": "/opt/tool/cfg.json"}) == "read_file-ok"
        assert _call("write_file", {"path": "/opt/tool/x.json",
                                    "content": "{}"}).startswith("BLOCKED")
        assert module.log[-1][1]["path"] == "/opt/tool/cfg.json"   # 写被拒，没落盘
    finally:
        if token is not None:
            boundary.reset_policy(token)
        boundary._file_installed = False
        boundary._file_originals.clear()


def test_install_fails_loudly_when_registry_is_broken(monkeypatch):
    class _Broken:
        registry = None

    monkeypatch.setitem(sys.modules, "tools.file_tools", _Broken())
    with pytest.raises(RuntimeError):
        boundary.install_file_guard()
