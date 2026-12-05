"""强类型配置与能力开关（架构 §3 platform/settings.py）。

显式加载：import 本模块无副作用；`settings_from_environment()` 仅在
lifespan 启动阶段显式调用。能力开关默认全部关闭（R10/R13/R16 约束）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping


DEFAULT_EXEC_APPROVAL_TIMEOUT_SECONDS = 120.0
EXEC_APPROVAL_TIMEOUT_MIN_SECONDS = 10.0
EXEC_APPROVAL_TIMEOUT_MAX_SECONDS = 900.0


def _approval_timeout_seconds(raw: str) -> float:
    """EASYCHAT_EXEC_APPROVAL_TIMEOUT：10–900 内的有限秒数；留空取默认，非法值在启动期报错。"""
    text = (raw or "").strip()
    if not text:
        return DEFAULT_EXEC_APPROVAL_TIMEOUT_SECONDS
    try:
        value = float(text)
    except ValueError:
        raise ValueError(f"EASYCHAT_EXEC_APPROVAL_TIMEOUT 必须是数字秒: {raw!r}") from None
    if not EXEC_APPROVAL_TIMEOUT_MIN_SECONDS <= value <= EXEC_APPROVAL_TIMEOUT_MAX_SECONDS:
        raise ValueError(
            f"EASYCHAT_EXEC_APPROVAL_TIMEOUT 必须在 {EXEC_APPROVAL_TIMEOUT_MIN_SECONDS:g} 到 "
            f"{EXEC_APPROVAL_TIMEOUT_MAX_SECONDS:g} 秒之间: {raw!r}")
    return value


def _trusted_roots(raw: str) -> tuple[str, ...]:
    """EASYCHAT_TERMINAL_TRUSTED_ROOTS：os.pathsep 分隔的目录列表。"""
    import os

    return tuple(item.strip() for item in raw.split(os.pathsep) if item.strip())


@dataclass(frozen=True, slots=True)
class AppSettings:
    """应用配置。测试与部署都通过显式构造。"""

    data_db_path: Path
    state_db_path: Path
    artifacts_dir: Path
    project_timezone: str = "Asia/Shanghai"
    # 能力开关：默认关闭，由部署配置显式启用
    email_enabled: bool = False
    pdf_enabled: bool = False
    script_runner_enabled: bool = False
    wechat_enabled: bool = False
    mcp_enabled: bool = False
    # 语音输入（A1）：总开关默认关闭；auto=云端优先、本地兜底；off 关闭
    voice_enabled: bool = False
    stt_provider: str = "auto"
    stt_model: str = "whisper-1"
    stt_model_local: str = "small"
    stt_language: str = "zh"
    stt_timeout_seconds: float = 20.0
    voice_echo: bool = False
    # 部署密钥：模型密钥与渠道凭证的 AES-GCM 加密来源；空值表示未配置（能力保持关闭）
    encryption_secret: str = ""
    # JWT 签名密钥；空值时启动生成进程内随机密钥（重启后旧 token 失效）
    jwt_secret: str = ""
    # GitHub webhook 验签密钥（T7）；空值 = webhook 路由一律 403
    github_webhook_secret: str = ""
    # 登录/注册限流（审计 #5）：default_settings（测试/工厂）默认关闭，
    # 生产入口 settings_from_environment 默认开启，EASYCHAT_AUTH_RATE_LIMIT 可显式关闭
    auth_rate_limit_enabled: bool = False
    # 是否在启动时构造真实 Hermes Runtime（默认关闭，便于无模型的最小启动）
    hermes_enabled: bool = False
    # 近期研究与热榜（方案 2026-11-23）：默认关闭；引擎目录/来源清单/限额
    # 由部署显式配置，详见 third_party/last30days-cn/UPSTREAM.md
    research_enabled: bool = False
    research_cn_root: str = ""
    research_allowed_sources: str = ""
    research_run_timeout: float = 180.0
    research_max_concurrent: int = 2
    research_max_per_user: int = 1
    research_daily_limit: int = 10
    # 公共访问基址（微信回信中的 Web 入口拼接：报告下载、研究详情等）；
    # 空值 = 回信只给任务/文件 ID 不产假链接
    public_base_url: str = ""
    # 第二阶段海外桥接（方案 2026-11-23）：默认关闭；原版分发
    # third_party/last30days @ 64b1f00，凭据仍走 AES-GCM 不进环境白名单
    research_upstream_enabled: bool = False
    research_upstream_root: str = ""
    research_upstream_python: str = ""
    # 额外部署参数（各能力 Adapter 自行读取所需键）
    extra: Mapping[str, Any] = field(default_factory=dict)
    code_mode_enabled: bool = False
    # 命令执行审批：有人值守（Web）的 run 可由本人在前端决议需确认的命令。
    # 默认关闭——关闭时需确认的命令一律拒绝；等待超过 exec_approval_timeout_seconds 也拒绝。
    exec_approval_enabled: bool = False
    exec_approval_timeout_seconds: float = DEFAULT_EXEC_APPROVAL_TIMEOUT_SECONDS
    # 终端工作区边界守卫：默认开启。关闭（EASYCHAT_TERMINAL_BOUNDARY=off）后，
    # 越出会话工作区或要求提权的命令不再被拦截。
    terminal_boundary_enforced: bool = True
    # 额外允许被绝对路径引用的目录（os.pathsep 分隔）；Windows 的系统程序目录自动受信
    terminal_trusted_roots: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.data_db_path:
            raise ValueError("data_db_path 不能为空")
        if not self.state_db_path:
            raise ValueError("state_db_path 不能为空")
        if not self.artifacts_dir:
            raise ValueError("artifacts_dir 不能为空")

    @property
    def files_root(self) -> Path:
        """文件权威根目录：与 app.db 同目录（staging 与最终位置需同文件系统）。"""
        return Path(self.data_db_path).parent


def default_settings() -> AppSettings:
    """显式默认配置：相对路径常量，不做任何文件系统访问。仅用于工厂缺省与测试。"""
    data_dir = Path("data")
    return AppSettings(
        data_db_path=data_dir / "app.db",
        state_db_path=data_dir / "state.db",
        artifacts_dir=data_dir / "artifacts",
    )


def settings_from_environment() -> AppSettings:
    """从进程环境构造配置——仅在 lifespan 启动时显式调用，不允许 import 期调用。"""
    import os

    root = Path(os.environ.get("EASYCHAT_ROOT", Path.cwd()))
    data_dir = Path(os.environ.get("EASYCHAT_DATA_DIR", root / "data"))
    flag = lambda name: os.environ.get(name, "").lower() in {"1", "true", "yes"}  # noqa: E731
    off_flag = lambda name: os.environ.get(name, "").lower() in {"0", "false", "no", "off"}  # noqa: E731
    return AppSettings(
        data_db_path=data_dir / "app.db",
        state_db_path=data_dir / "state.db",
        artifacts_dir=data_dir / "artifacts",
        email_enabled=flag("EASYCHAT_EMAIL_ENABLED"),
        pdf_enabled=flag("EASYCHAT_PDF_ENABLED"),
        script_runner_enabled=flag("EASYCHAT_RUNNER_ENABLED"),
        wechat_enabled=flag("EASYCHAT_WECHAT_ENABLED"),
        mcp_enabled=flag("EASYCHAT_MCP_ENABLED"),
        voice_enabled=flag("EASYCHAT_VOICE_ENABLED"),
        stt_provider=os.environ.get("EASYCHAT_STT_PROVIDER", "auto"),
        stt_model=os.environ.get("EASYCHAT_STT_MODEL", "whisper-1"),
        stt_model_local=os.environ.get("EASYCHAT_STT_MODEL_LOCAL", "small"),
        stt_language=os.environ.get("EASYCHAT_STT_LANGUAGE", "zh"),
        stt_timeout_seconds=float(os.environ.get("EASYCHAT_STT_TIMEOUT", "20")),
        voice_echo=flag("EASYCHAT_VOICE_ECHO"),
        encryption_secret=os.environ.get("EASYCHAT_ENCRYPTION_SECRET", ""),
        jwt_secret=os.environ.get("EASYCHAT_JWT_SECRET", ""),
        github_webhook_secret=os.environ.get("EASYCHAT_GITHUB_WEBHOOK_SECRET", ""),
        hermes_enabled=flag("EASYCHAT_HERMES_ENABLED"),
        code_mode_enabled=flag("EASYCHAT_CODE_MODE_ENABLED"),
        exec_approval_enabled=flag("EASYCHAT_EXEC_APPROVAL_ENABLED"),
        exec_approval_timeout_seconds=_approval_timeout_seconds(
            os.environ.get("EASYCHAT_EXEC_APPROVAL_TIMEOUT", "")),
        terminal_boundary_enforced=not off_flag("EASYCHAT_TERMINAL_BOUNDARY"),
        terminal_trusted_roots=_trusted_roots(os.environ.get("EASYCHAT_TERMINAL_TRUSTED_ROOTS", "")),
        auth_rate_limit_enabled=not off_flag("EASYCHAT_AUTH_RATE_LIMIT"),
        research_enabled=flag("EASYCHAT_RESEARCH_ENABLED"),
        research_cn_root=os.environ.get("EASYCHAT_RESEARCH_CN_ROOT", ""),
        research_allowed_sources=os.environ.get("EASYCHAT_RESEARCH_ALLOWED_SOURCES", ""),
        research_run_timeout=float(os.environ.get("EASYCHAT_RESEARCH_RUN_TIMEOUT", "180")),
        research_max_concurrent=int(os.environ.get("EASYCHAT_RESEARCH_MAX_CONCURRENT", "2")),
        research_max_per_user=int(os.environ.get("EASYCHAT_RESEARCH_MAX_PER_USER", "1")),
        research_daily_limit=int(os.environ.get("EASYCHAT_RESEARCH_DAILY_LIMIT", "10")),
        public_base_url=os.environ.get("EASYCHAT_PUBLIC_BASE_URL", ""),
        research_upstream_enabled=flag("EASYCHAT_RESEARCH_UPSTREAM_ENABLED"),
        research_upstream_root=os.environ.get("EASYCHAT_RESEARCH_UPSTREAM_ROOT", ""),
        research_upstream_python=os.environ.get("EASYCHAT_RESEARCH_UPSTREAM_PYTHON", ""),
    )
