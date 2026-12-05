"""工作区边界守卫（Hermes 适配层）：终端命令 + file 工具族两条挂点。

终端侧挂在 Hermes 自己的守卫链之后：hardline / 危险模式 / 审批先由内核判定，被它放行的
命令再过一遍工作区边界——引用了会话工作区之外的位置、或要求提权的命令需要确认。
文件侧替换 registry 的 4 个 handler（read_file/search_files 读通道，write_file/patch 写通道；
V4A patch 头里的路径同口径提取）：语义对照 ArcheScientist zD——写仅限工作区，读可加可信根。

- 只管宿主执行（``env_type == "local"``）；隔离容器里的命令不受宿主工作区约束；
- 没有绑定策略的调用方（非 EasyChat 发起的 run）不介入；
- 无人值守的 run 拒绝；有人值守且启用审批的 run 阻塞等待本人决议；
- 用户选「允许会话」后，本 run 内**同一通道**不再为越界询问（终端命令 /
  文件读取 / 文件写入分别计帐，批准不跨通道）。
"""
from __future__ import annotations

import contextvars
import importlib
import logging
import threading
from dataclasses import dataclass, field
from typing import Any

from backend.runtime.approvals import ATTENDED_SOURCES, CHOICE_ONCE, CHOICE_SESSION
from backend.runtime.boundary import (
    PRIVILEGE,
    UNVERIFIABLE,
    BoundaryVerdict,
    classify,
    classify_path,
)

logger = logging.getLogger(__name__)

LOCAL_BACKEND = "local"
_LOCK = threading.Lock()
_POLICY: contextvars.ContextVar = contextvars.ContextVar("easychat_boundary_policy", default=None)
_installed = False
_original: Any = None

# 「允许会话」按通道记帐：批准只解锁批准时的那一类调用，不跨通道
# （对一次外部「读取」批会话，不能顺带解锁后续外部「写入」）。
AXIS_TERMINAL = "terminal"        # 终端命令的越界 / 提权
AXIS_FILE_READ = "file_read"      # read_file / search_files 读通道
AXIS_FILE_WRITE = "file_write"    # write_file / patch 写通道


@dataclass
class BoundaryPolicy:
    """单个 run 的边界策略。``approvals`` 为 None 表示该 run 没有审批通道。"""

    workspace: str | None
    approvals: Any | None
    source: str = ""
    trusted_roots: tuple[str, ...] = ()
    # 本 run 内用户批过「允许会话」的通道集合；批准只对本通道有效
    escape_allowed: set[str] = field(default_factory=set)


def bind_policy(policy: BoundaryPolicy) -> contextvars.Token:
    return _POLICY.set(policy)


def reset_policy(token: contextvars.Token) -> None:
    _POLICY.reset(token)


def install() -> None:
    """幂等地把守卫接到 ``terminal_tool._check_all_guards`` 之后。

    入口不存在时抛 ``RuntimeError``：宁可启动失败，也不能静默失去边界守卫。
    """
    global _installed, _original
    terminal_tool = importlib.import_module("tools.terminal_tool")
    with _LOCK:
        if _installed:
            return
        original = getattr(terminal_tool, "_check_all_guards", None)
        if original is None:
            raise RuntimeError("Hermes terminal_tool 缺少 _check_all_guards，无法安装工作区边界守卫")
        _original = original
        terminal_tool._check_all_guards = _guarded
        _installed = True


def uninstall() -> None:
    """还原内核原函数。仅供测试在替换 ``tools.terminal_tool`` 前后使用。"""
    global _installed, _original
    terminal_tool = importlib.import_module("tools.terminal_tool")
    with _LOCK:
        if _installed and getattr(terminal_tool, "_check_all_guards", None) is _guarded:
            terminal_tool._check_all_guards = _original
        _installed = False
        _original = None


def _guarded(command: str, env_type: str, *args: Any, **kwargs: Any) -> dict:
    result = _original(command, env_type, *args, **kwargs)
    if not result.get("approved"):
        return result                      # 内核已拦截或转人工审批：不二次加工
    if env_type != LOCAL_BACKEND:
        return result                      # 隔离容器内的命令不触及宿主工作区
    policy = _POLICY.get()
    if policy is None:
        return result                      # 不是 EasyChat 发起的 run
    verdict = classify(command, workspace=policy.workspace, trusted_roots=policy.trusted_roots)
    if not verdict.escapes or AXIS_TERMINAL in policy.escape_allowed:
        return result
    if _kernel_approved_covers(result, verdict):
        # 内核刚就同一条命令拿到本人批准，且批准描述已覆盖本次越界的全部原因
        # （提权类：内核对 sudo -l/-s、Start-Process -Verb RunAs 的描述就是
        # 「提权」，boundary 的 PRIVILEGE 不提供新信息）——不再二次询问。
        # 工作区越界（OUTSIDE_WORKSPACE）内核看不到，仍要问。
        logger.info("[boundary] 内核批准已覆盖越界原因，跳过二次询问 run_id=%s reasons=%s",
                    getattr(policy.approvals, "run_id", "-"), verdict.reasons)
        return result
    if policy.approvals is not None and policy.approvals.attended and result.get("user_approved"):
        verdict = BoundaryVerdict(verdict.reasons,
                                  f"{verdict.detail}（危险模式已获批准，此次确认针对工作区越界）")
    return _confirm(policy, command, verdict)


def _kernel_approved_covers(result: dict, verdict: BoundaryVerdict) -> bool:
    """内核刚发生的本人批准是否已覆盖 boundary 想问的全部原因。"""
    if not result.get("user_approved"):
        return False
    return all(reason == PRIVILEGE for reason in verdict.reasons)


def _display(command: str) -> str:
    """给人看的命令文本：与内核自己的审批提示一样先脱敏（内核在 approval.py:2426-2428 这么做）。

    脱敏不可用时隐藏命令文本而不是原样展示：批准者看不到内容可以选择拒绝，
    但不能让密钥因为一次界面展示而泄露。
    """
    try:
        from agent.redact import redact_sensitive_text

        return redact_sensitive_text(command)
    except Exception:  # noqa: BLE001
        return "（命令文本无法脱敏，已隐藏）"


def _confirm(policy: BoundaryPolicy, command: str, verdict: BoundaryVerdict) -> dict:
    reason = verdict.detail or "、".join(verdict.reasons)
    shown = _display(command)
    if policy.approvals is not None and policy.approvals.attended:
        choice = policy.approvals.request(shown, f"命令可能离开会话工作区或要求提权：{reason}")
        if choice == CHOICE_SESSION:
            policy.escape_allowed.add(AXIS_TERMINAL)
        if choice in (CHOICE_ONCE, CHOICE_SESSION):
            logger.warning("[boundary] 用户批准越界命令 run_id=%s reasons=%s command=%r",
                           policy.approvals.run_id, verdict.reasons, shown[:160])
            return {"approved": True, "message": None, "user_approved": True, "description": reason}
    logger.warning("[boundary] 拒绝越界命令 run_id=%s source=%s reasons=%s command=%r",
                   getattr(policy.approvals, "run_id", "-"), policy.source, verdict.reasons,
                   shown[:160])
    return {"approved": False, "description": reason, "message": _deny_message(policy, reason)}


def _deny_message(policy: BoundaryPolicy, reason: str) -> str:
    """给模型看的拒绝理由：说清为什么被拒、下一步该做什么，且不许换写法绕过。"""
    head = f"BLOCKED: 这条命令引用了会话工作区之外的位置或要求提权（{reason}）"
    if policy.approvals is not None and policy.approvals.attended:
        return f"{head}，用户没有批准（拒绝或超时）。不要重试，也不要换写法绕过。"
    if policy.source in ATTENDED_SOURCES:
        return (f"{head}。当前部署未启用命令审批，这类命令不会执行。不要重试，也不要换写法绕过；"
                "请只在工作区内操作，或告知用户自行处理该位置。")
    return (f"{head}，而当前执行无人值守、无法请求审批。不要重试，也不要换写法绕过；"
            "请只在工作区内操作，或告知用户改由本人在 Web 端发起并审批。")


# ─── 文件工具的工作区边界守卫 ─────────────────────────────────────────────────
#
# 对照 ArcheScientist 的 zD：read/grep/find/ls 与 write/edit 全部声明
# requiresWorkspaceBoundary，$9 逐路径判定（读可借只读根，写仅工作区）。
# 终端守卫只看命令文本；file 工具拿到的是结构化 path 参数，可以做确定性判定。
#
# 挂点：registry 的 ToolEntry.handler 是运行时可换属性（dispatch 每次调用时
# 读取 entry.handler），替换后所有经 handle_function_call 的分发都会经过守卫。
# 与 terminal 的 install/uninstall 同一套幂等模式。

_FILE_READ_TOOLS = ("read_file", "search_files")
_FILE_WRITE_TOOLS = ("write_file", "patch")
_FILE_GUARDED_TOOLS = _FILE_READ_TOOLS + _FILE_WRITE_TOOLS

_file_installed = False
_file_originals: dict[str, Any] = {}


def install_file_guard() -> None:
    """幂等地给 file 工具族挂工作区边界守卫。

    注册表里找不到目标工具时抛 ``RuntimeError``：宁可启动失败，也不能静默
    失去文件边界守卫。
    """
    global _file_installed
    file_tools = importlib.import_module("tools.file_tools")
    registry = getattr(file_tools, "registry", None)
    if registry is None:
        raise RuntimeError("Hermes tools.registry 缺少 registry 单例，无法安装文件边界守卫")
    with _LOCK:
        for name in _FILE_GUARDED_TOOLS:
            entry = registry.get_entry(name)
            if entry is None or getattr(entry, "handler", None) is None:
                raise RuntimeError(f"Hermes 工具 {name} 未注册，无法安装文件边界守卫")
        for name in _FILE_GUARDED_TOOLS:
            entry = registry.get_entry(name)
            existing = entry.handler
            if getattr(existing, "_easychat_boundary", False):
                continue   # 已包装（如 bootstrap 先装过）：不二次包，也不覆盖 originals
            _file_originals[name] = existing
            write = name in _FILE_WRITE_TOOLS
            entry.handler = _make_file_handler_guard(existing, write=write)
        _file_installed = True


def uninstall_file_guard() -> None:
    """还原注册表处理器。仅供测试在替换 ``tools.file_tools`` 前后使用。"""
    global _file_installed
    file_tools = importlib.import_module("tools.file_tools")
    registry = getattr(file_tools, "registry", None)
    with _LOCK:
        if not _file_installed or registry is None:
            _file_originals.clear()
            _file_installed = False
            return
        for name, handler in _file_originals.items():
            entry = registry.get_entry(name)
            if entry is not None and getattr(entry, "handler", None) is not None:
                entry.handler = handler
        _file_originals.clear()
        _file_installed = False


def _make_file_handler_guard(handler: Any, *, write: bool):
    """包一层边界判定：先判路径，放行才调原处理器。"""

    def _guarded_handler(args: dict, **kwargs: Any):
        policy = _POLICY.get()
        if policy is None:
            return handler(args, **kwargs)     # 不是 EasyChat 发起的 run
        axis = AXIS_FILE_WRITE if write else AXIS_FILE_READ
        paths = _extract_file_paths(args)
        verdict = _classify_file_paths(paths, policy, write=write,
                                       task_id=str(kwargs.get("task_id") or "default"))
        if not verdict.escapes or axis in policy.escape_allowed:
            return handler(args, **kwargs)
        denial = _confirm_file(policy, paths, verdict, write=write)
        if denial is None:
            return handler(args, **kwargs)     # 本人批准（once/session）：照常执行
        return denial

    _guarded_handler.__name__ = f"boundary_guarded_{getattr(handler, '__name__', 'handler')}"
    _guarded_handler._easychat_boundary = True   # 幂等标记：install 不二次包装
    return _guarded_handler


def _extract_file_paths(args: dict) -> list[str]:
    """收集一次调用涉及的全部路径：显式 path 与 V4A patch 头（kernel file_tools
    的同款提取口径——Update/Add/Delete 头与 Move 头的两侧）。"""
    paths: list[str] = []
    raw = args.get("path")
    if isinstance(raw, str) and raw.strip():
        paths.append(raw)
    patch_text = args.get("patch")
    if args.get("mode") == "patch" and isinstance(patch_text, str) and patch_text:
        import re as _re

        for m in _re.finditer(r"^\*\*\*\s*(?:Update|Add|Delete)\s+File:\s*(.+)$",
                              patch_text, _re.MULTILINE):
            paths.append(m.group(1).strip())
        for m in _re.finditer(r"^\*\*\*\s*Move\s+File:\s*(.+?)\s*->\s*(.+)$",
                              patch_text, _re.MULTILINE):
            paths.append(m.group(1).strip())
            paths.append(m.group(2).strip())
    return paths


def _classify_file_paths(paths: list[str], policy: BoundaryPolicy, *,
                         write: bool, task_id: str = "default") -> BoundaryVerdict:
    """把涉及的路径解析成绝对路径后逐个判定；任一越界即整次调用需要确认。

    解析复用内核的 ``_resolve_path_for_task``（``~`` 展开、Git Bash 盘符翻译、
    相对路径锚定任务工作目录），保证守卫看到的路径与内核将要读写的路径一致。
    """
    if not paths:
        return BoundaryVerdict()
    reasons: list[str] = []
    details: list[str] = []
    try:
        from tools.file_tools import _resolve_path_for_task
    except Exception:  # noqa: BLE001  内核未装载：按最严情况处理
        return BoundaryVerdict((UNVERIFIABLE,), "内核路径解析不可用")
    for raw in paths:
        try:
            resolved = str(_resolve_path_for_task(raw, task_id=task_id))
        except Exception:  # noqa: BLE001  解析失败按不可确认处理
            reasons.append(UNVERIFIABLE)
            details.append(f"路径无法解析（{raw}）")
            continue
        verdict = classify_path(resolved, workspace=policy.workspace,
                                trusted_roots=policy.trusted_roots, write=write)
        for reason in verdict.reasons:
            if reason not in reasons:
                reasons.append(reason)
        if verdict.detail:
            details.append(verdict.detail)
    return BoundaryVerdict(tuple(reasons), "；".join(details))


def _confirm_file(policy: BoundaryPolicy, paths: list[str], verdict: BoundaryVerdict,
                  *, write: bool) -> dict:
    """文件调用的确认/拒绝。返回 None 表示放行；否则返回给模型的拒绝结果文本。"""
    reason = verdict.detail or "、".join(verdict.reasons)
    axis = "写入" if write else "读取"
    shown_paths = [p for p in paths if isinstance(p, str)][:5]
    description = (
        f"文件{axis}可能离开会话工作区（{reason}）：{'; '.join(shown_paths)}"
    )
    if policy.approvals is not None and policy.approvals.attended:
        choice = policy.approvals.request(description, f"文件{axis}边界确认：{reason}")
        if choice == CHOICE_SESSION:
            policy.escape_allowed.add(AXIS_FILE_WRITE if write else AXIS_FILE_READ)
        if choice in (CHOICE_ONCE, CHOICE_SESSION):
            logger.warning("[boundary] 用户批准越界文件调用 run_id=%s reasons=%s paths=%r",
                           policy.approvals.run_id, verdict.reasons, shown_paths)
            return None
    logger.warning("[boundary] 拒绝越界文件调用 run_id=%s source=%s reasons=%s paths=%r",
                   getattr(policy.approvals, "run_id", "-"), policy.source,
                   verdict.reasons, shown_paths)
    head = f"BLOCKED: 这次文件{axis}的目标在会话工作区之外（{reason}）"
    if policy.approvals is not None and policy.approvals.attended:
        return f"{head}，用户没有批准（拒绝或超时）。不要重试，也不要换写法绕过。"
    if policy.source in ATTENDED_SOURCES:
        return (f"{head}。当前部署未启用命令审批，这类调用不会执行。不要重试，也不要换写法绕过；"
                "请只在工作区内读写，或告知用户自行处理该位置。")
    return (f"{head}，而当前执行无人值守、无法请求审批。不要重试，也不要换写法绕过；"
            "请只在工作区内读写，或告知用户改由本人在 Web 端发起并审批。")
