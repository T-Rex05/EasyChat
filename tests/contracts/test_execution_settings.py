"""命令审批与边界守卫的配置契约：审批默认关、守卫默认开、非法超时终止启动。"""
from __future__ import annotations

import os

import pytest

from backend.platform.settings import default_settings, settings_from_environment

NAMES = ("EASYCHAT_EXEC_APPROVAL_ENABLED", "EASYCHAT_EXEC_APPROVAL_TIMEOUT",
         "EASYCHAT_TERMINAL_BOUNDARY", "EASYCHAT_TERMINAL_TRUSTED_ROOTS")


def _clear(monkeypatch):
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)


def test_defaults_deny_approval_and_enforce_boundary(monkeypatch):
    _clear(monkeypatch)
    settings = settings_from_environment()
    assert settings.exec_approval_enabled is False
    assert settings.exec_approval_timeout_seconds == 120.0
    assert settings.terminal_boundary_enforced is True
    assert settings.terminal_trusted_roots == ()
    factory = default_settings()
    assert factory.exec_approval_enabled is False and factory.terminal_boundary_enforced is True


def test_environment_enables_approval_and_lists_trusted_roots(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("EASYCHAT_EXEC_APPROVAL_ENABLED", "true")
    monkeypatch.setenv("EASYCHAT_EXEC_APPROVAL_TIMEOUT", "45")
    monkeypatch.setenv("EASYCHAT_TERMINAL_TRUSTED_ROOTS", f"/opt/sdk{os.pathsep} /var/cache ")
    settings = settings_from_environment()
    assert settings.exec_approval_enabled is True
    assert settings.exec_approval_timeout_seconds == 45.0
    assert settings.terminal_boundary_enforced is True          # 未设置 = 开启
    assert settings.terminal_trusted_roots == ("/opt/sdk", "/var/cache")


@pytest.mark.parametrize("value", ["off", "false", "0", "no"])
def test_boundary_guard_can_be_switched_off(monkeypatch, value):
    _clear(monkeypatch)
    monkeypatch.setenv("EASYCHAT_TERMINAL_BOUNDARY", value)
    assert settings_from_environment().terminal_boundary_enforced is False


@pytest.mark.parametrize("raw", ["0", "-5", "9", "901", "abc", "nan", "inf"])
def test_out_of_range_or_invalid_timeout_stops_startup(monkeypatch, raw):
    _clear(monkeypatch)
    monkeypatch.setenv("EASYCHAT_EXEC_APPROVAL_TIMEOUT", raw)
    with pytest.raises(ValueError, match="EASYCHAT_EXEC_APPROVAL_TIMEOUT"):
        settings_from_environment()


def test_blank_timeout_falls_back_to_default(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("EASYCHAT_EXEC_APPROVAL_TIMEOUT", " ")
    assert settings_from_environment().exec_approval_timeout_seconds == 120.0
