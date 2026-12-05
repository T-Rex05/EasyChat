"""宿主命令的工作区边界分类（runtime 公共层，不依赖 Hermes）。

回答一个问题：这条 shell 命令是否引用了会话工作区**之外**的位置，或要求提权？
命中不等于恶意，只表示「应当先问人」。来源是 ArcheScientist 的 O9/z9 启发式，
按 EasyChat 的无人值守语义改写。

明确的能力边界（不是沙箱）：
- 不解析 shell 语法，不做变量展开、`cd` 链、别名与管道分析；
- `%VAR%`、`$VAR` 间接引用的路径无法解析，不判定；
- `python -c "open(...)"` 这类由解释器发起的文件访问不在覆盖范围内。
它的价值是把**非对抗性**的越界从「静默发生」变成「先问人」。
"""
from __future__ import annotations

import ntpath
import posixpath
import re
import sys
from dataclasses import dataclass

PRIVILEGE = "privilege_escalation"      # sudo / runas / Start-Process -Verb RunAs
OUTSIDE_WORKSPACE = "outside_workspace" # 引用了工作区之外的位置
UNVERIFIABLE = "unverifiable"           # 输入不是可分析的字符串

WIN32 = "win32"
POSIX = "posix"

# `sudo`、`runas` 作为独立命令词出现
_PRIVILEGE_RE = re.compile(r"(^|[\s;&|(`])(?:sudo|runas)(?:\s|$|[;&|)`])")
# 注意：不能写 `\b-Verb`——空格与 `-` 之间没有单词边界，`\b` 会让最典型的
# `Start-Process cmd -Verb RunAs` 永远匹配不上（ArcheScientist 的 O9 正则即有此缺陷）。
_RUNAS_RE = re.compile(r"Start-Process\b[^\r\n]*-Verb\s+RunAs\b", re.IGNORECASE)
# `~` 只在词首才算 home（`HEAD~3`、`branch~` 不算）
_HOME_RE = re.compile(r"(?:^|[\s\"'=<>(])~(?:[\\/]|$|[\s;&|)'\"])|\$HOME\b|\$\{HOME\}")
# Windows 用户目录环境变量：仅 Windows 平台有意义（cmd 的 %VAR%、PowerShell 的 $env:、
# Git Bash 的 $VAR 三种写法）
_WIN_HOME_RE = re.compile(
    r"%(?:USERPROFILE|HOMEDRIVE|HOMEPATH|APPDATA|LOCALAPPDATA|PROGRAMDATA)%"
    r"|\$(?:env:)?(?:USERPROFILE|HOME|HOMEDRIVE|HOMEPATH|APPDATA|LOCALAPPDATA|PROGRAMDATA)\b",
    re.IGNORECASE,
)
# `..` 作为一个路径段（`v1..2`、`a...b`、`HEAD~3..HEAD` 不算）
_PARENT_RE = re.compile(r"(?:^|[\s\"'=<(])\.\.(?:[\\/]|$|[\s;&|)'\"])")
# 盘符绝对路径。引号包裹的路径允许含空格（引号必须在盘符之前打开）；
# 裸路径以空白为止。前面的 `/`、`\` 不算路径起点，否则 `findstr /c:"x"` 这类开关
# 会被误判成盘符 `c:`。
_WIN_PATH_RE = re.compile(
    r"""(?<![A-Za-z0-9_/\\])(
          ["'][A-Za-z]:[\\/][^"'\r\n]*["']
          |[A-Za-z]:[\\/][^\s"'`|;&<>()*?]*
        )""",
    re.VERBOSE,
)
# UNC：反斜杠形式，或形状严格的正斜杠形式（`//host/share`；`a // b`、URL 不算）
_UNC_RE = re.compile(
    r"(?:^|[\s\"'=<(])(?:\\\\[^\s\"'`|;&<>()/]|//[\w.\-]+/[\w.$\-]+)"
)
# POSIX 绝对路径（照搬 ArcheScientist z9，但允许单独的 `/`：`ls /`、`cd /` 也是离开工作区；
# `://` 不会命中）
_POSIX_ABS_RE = re.compile(
    r"(?:^|[\s\"'=<>:(])(/(?:[^\s\"'`|;&<>()/][^\s\"'`|;&<>()]*)?)(?=[\s\"'`|;&<>()]|$)"
)
_DEV_NODES = frozenset({"/dev/null", "/dev/stdin", "/dev/stdout", "/dev/stderr"})
# Windows 上唯一有意义的 POSIX 路径：WSL / Cygwin 对宿主盘的交叉引用
_CROSS_MOUNT_RE = re.compile(r"^/(?:mnt|cygdrive)/[a-z](?:/|$)", re.IGNORECASE)
# POSIX 系统工具链前缀：按绝对路径调用系统解释器/工具是正常用法（`/usr/bin/python3`），
# 不算离开工作区。`/etc`、`/var`、`/tmp`、`/home`、`/root`、`/proc` 不在其中。
POSIX_SYSTEM_PREFIXES = ("/usr/", "/bin/", "/sbin/", "/lib/", "/lib64/", "/opt/")


@dataclass(frozen=True, slots=True)
class BoundaryVerdict:
    reasons: tuple[str, ...] = ()
    detail: str = ""

    @property
    def escapes(self) -> bool:
        return bool(self.reasons)


MODE_READ = "read"
MODE_WRITE = "write"


def classify_path(path: object, *, workspace: str | None, platform: str | None = None,
                  trusted_roots: tuple[str, ...] = (), write: bool = False) -> BoundaryVerdict:
    """判断一个**文件路径**（非命令文本）是否落在允许的根之内。

    与 :func:`classify`（命令文本启发式）不同：这里拿到的是结构化的路径参数，
    可以做确定性的判定——不存在启发式漏判，只有文档化的两类边界：

    - 目标与允许根**两侧都先经 ``realpath``** 再比较：工作区内的符号链接 /
      junction 指向外部时按外部处理（superagent 克隆的外部仓库可能自带恶意链接，
      2026-12-05 真实内核探针曾证实可借此写穿，现按真实指向判定）；
    - ``path`` 不是字符串时按 ``UNVERIFIABLE`` 处理。

    语义对照 ArcheScientist ``$9`` 的路径分支：
    - ``write=True``：只允许 ``workspace``（可信根是读通道，不是写通道）；
    - ``write=False``：允许 ``workspace`` ∪ ``trusted_roots``（POSIX 额外信任
      :data:`POSIX_SYSTEM_PREFIXES`）；
    - ``workspace`` 为空：没有已知工作区，任何路径都「无法确认」→ 拒绝（最严情况）。
    调用方负责先把 ``~`` 与相对路径展开为绝对路径（展开语义与内核保持一致，
    见 hermes 层守卫）。
    """
    if not isinstance(path, str):
        return BoundaryVerdict((UNVERIFIABLE,), "路径不是字符串，无法分析")
    text = path.strip()
    if not text:
        return BoundaryVerdict()
    win = (platform or default_platform()) == WIN32

    def _real(p: str) -> str:
        # 按 platform 参数选 path 模块而不是按宿主系统：保证测试在任一平台
        # 跑出同一判定。realpath 解析已存在的符号链接 / junction，不存在的
        # 尾部原样保留——链接组件总在已存在的前缀里，足以识破指针逃逸。
        return (ntpath if win else posixpath).realpath(p)

    root = workspace.strip() if isinstance(workspace, str) and workspace.strip() else None
    if win:
        roots: tuple[str, ...] = (root,) if root else ()
        allowed = roots if write else roots + tuple(r for r in trusted_roots if r)
        if _inside(_real(text), tuple(_real(r) for r in allowed if r), norm=_norm_nt, sep="\\"):
            return BoundaryVerdict()
        detail = f"路径在允许的根之外（{text}）"
        if not root:
            detail = f"没有已知工作区，无法确认路径归属（{text}）"
        return BoundaryVerdict((OUTSIDE_WORKSPACE,), detail)
    # POSIX：可信根与系统前缀都是**读通道**；写只允许工作区本身（与 Windows 分支同口径，
    # 否则配置的 EASYCHAT_TERMINAL_TRUSTED_ROOTS 目录在 Linux 上会被 file 工具直接写入）。
    if write:
        posix_roots = tuple(_real(r) for r in (root,) if r)
    else:
        posix_roots = tuple(_real(r) for r in (root, *trusted_roots) if r) + POSIX_SYSTEM_PREFIXES
    if _inside(_real(text), posix_roots, norm=_norm_posix, sep="/"):
        return BoundaryVerdict()
    detail = f"路径在允许的根之外（{text}）"
    if not root:
        detail = f"没有已知工作区，无法确认路径归属（{text}）"
    return BoundaryVerdict((OUTSIDE_WORKSPACE,), detail)


def default_platform() -> str:
    return WIN32 if sys.platform == "win32" else POSIX


def _inside(path: str, roots: tuple[str, ...], *, norm, sep: str) -> bool:
    """path 是否落在任一 root 之内（词法规范化，不解析符号链接）。"""
    for root in roots:
        if not root:
            continue
        try:
            full = norm(path)
            base = norm(root).rstrip(sep)
        except (ValueError, OSError):
            continue
        if full == base or full.startswith(base + sep):
            return True
    return False


def _norm_nt(path: str) -> str:
    return ntpath.normcase(ntpath.normpath(path))


def _norm_posix(path: str) -> str:
    return posixpath.normpath(path)


def classify(command: object, *, workspace: str | None = None,
             platform: str | None = None,
             trusted_roots: tuple[str, ...] = ()) -> BoundaryVerdict:
    """判断命令是否可能离开 ``workspace``（会话工作区绝对路径）或要求提权。

    - ``workspace`` 为空表示没有已知工作区：此时任何绝对路径都视为「无法确认在工作区内」；
    - ``trusted_roots`` 是允许被绝对路径引用的其他根（如 Windows 的 ``%ProgramFiles%``）；
      POSIX 平台总是额外信任 :data:`POSIX_SYSTEM_PREFIXES`；
    - ``platform`` 取 ``"win32"`` / ``"posix"``，缺省按当前系统；测试显式传入以保证跨平台确定。
    """
    if not isinstance(command, str):
        return BoundaryVerdict((UNVERIFIABLE,), "命令不是字符串，无法分析")
    text = command.strip()
    if not text:
        return BoundaryVerdict()
    win = (platform or default_platform()) == WIN32
    root = workspace.strip() if isinstance(workspace, str) and workspace.strip() else None
    reasons: list[str] = []
    details: list[str] = []

    if _PRIVILEGE_RE.search(text) or _RUNAS_RE.search(text):
        reasons.append(PRIVILEGE)
        details.append("提权命令（sudo / runas / Start-Process -Verb RunAs）")

    if _HOME_RE.search(text) or (win and _WIN_HOME_RE.search(text)):
        reasons.append(OUTSIDE_WORKSPACE)
        details.append("用户目录引用（~ / $HOME / %USERPROFILE% 等）")
    if _PARENT_RE.search(text):
        reasons.append(OUTSIDE_WORKSPACE)
        details.append("父目录引用（..）")
    if win:
        unc = _UNC_RE.search(text)
        if unc is not None:
            reasons.append(OUTSIDE_WORKSPACE)
            details.append(f"UNC / 设备路径（{unc.group(0).strip()}）")
        nt_roots = tuple(r for r in (root, *trusted_roots) if r)
        for match in _WIN_PATH_RE.finditer(text):
            path = match.group(1).strip("\"'")
            if not _inside(path, nt_roots, norm=_norm_nt, sep="\\"):
                reasons.append(OUTSIDE_WORKSPACE)
                details.append(f"工作区外的绝对路径（{path}）")

    posix_roots = tuple(r for r in (root, *POSIX_SYSTEM_PREFIXES, *trusted_roots) if r)
    for match in _POSIX_ABS_RE.finditer(text):
        path = match.group(1)
        if path in _DEV_NODES:
            continue
        if win:
            # Windows 上 `/F`、`/s` 是命令开关，不是路径；只看 WSL / Cygwin 交叉引用
            if _CROSS_MOUNT_RE.match(path):
                reasons.append(OUTSIDE_WORKSPACE)
                details.append(f"对宿主盘的交叉引用（{path}）")
            continue
        if not _inside(path, posix_roots, norm=_norm_posix, sep="/"):
            reasons.append(OUTSIDE_WORKSPACE)
            details.append(f"工作区外的绝对路径（{path}）")

    return BoundaryVerdict(tuple(dict.fromkeys(reasons)), "；".join(details))
