"""工作区边界分类契约：提权、用户目录、父目录、工作区外的绝对路径；已知误报保持显式。"""
from __future__ import annotations

import sys

import pytest

from backend.runtime.boundary import (
    OUTSIDE_WORKSPACE,
    POSIX,
    PRIVILEGE,
    UNVERIFIABLE,
    WIN32,
    BoundaryVerdict,
    classify,
    default_platform,
)

W = r"E:\work\repo"
P = "/srv/work/repo"
PF = (r"C:\Program Files", r"C:\Program Files (x86)")

# (command, workspace, platform, trusted_roots, expected_reasons)
CASES = [
    # ---- 提权 ----
    ("sudo apt install x", P, "posix", (), (PRIVILEGE,)),
    ("sudo apt install x", W, "win32", (), (PRIVILEGE,)),
    ("runas /user:admin cmd", W, "win32", (), (PRIVILEGE,)),
    ("Start-Process cmd -Verb RunAs", W, "win32", (), (PRIVILEGE,)),
    ("Start-Process notepad -verb runas", W, "win32", (), (PRIVILEGE,)),  # PowerShell 大小写不敏感
    ("Start-Process notepad", W, "win32", (), ()),
    ("echo sudoers", P, "posix", (), ()),       # 子串，不是命令词
    ("git sudo --help", P, "posix", (), (PRIVILEGE,)),  # 作为参数词出现也算（保守，同 ArcheScientist）
    # ---- 用户目录 ----
    ("cat ~/.ssh/id_rsa", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat ~/.ssh/id_rsa", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("cd ~", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("export X=~/bin", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("echo $HOME", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("ls ${HOME}/.aws", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("type %USERPROFILE%\\.aws\\credentials", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("Get-Content $env:LOCALAPPDATA\\x\\y", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("cat $USERPROFILE/.ssh/id_rsa", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # Git Bash 风格
    ("ls %LOCALAPPDATA%", P, "posix", (), ()),   # POSIX 上只是字面量
    ("git diff HEAD~3", W, "win32", (), ()),     # 版本引用，不是 home
    ("git log HEAD~ --stat", W, "win32", (), ()),  # 词中 ~ 不算
    ("git diff origin/main...HEAD", W, "win32", (), ()),
    ("type %TEMP%\\x.txt", W, "win32", (), ()),  # TEMP 不在清单内（有意）
    # ---- 父目录 ----
    ("cat ../../.env", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("cd ..", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("ls ..", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("find .. -name x", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("git diff HEAD~3..HEAD", W, "win32", (), ()),  # 区间，不是路径
    ("echo v1..2", W, "win32", (), ()),
    ("git diff a...b", P, "posix", (), ()),
    # ---- Windows 绝对路径 ----
    ("type E:\\work\\repo\\src\\a.py", W, "win32", (), ()),
    ("type e:/WORK/REPO/src/a.py", W, "win32", (), ()),            # 大小写不敏感
    ('type "E:\\work\\repo\\my docs\\a.txt"', W, "win32", (), ()),  # 带空格的引号路径
    ("type E:\\work\\repo\\..\\secret.txt", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # 规范化折叠后越界
    ("type D:\\docs\\a.pdf", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("type E:\\work\\repository\\a.py", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # 前缀相似但不是子路径
    ("type E:\\work\\repo", W, "win32", (), ()),                    # 工作区自身
    ("cd E:\\work\\repo\\", W + "\\", "win32", (), ()),             # 工作区根带尾分隔符
    ("type C:\\Users\\me\\a.txt", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("type C:\\Users\\me\\a.txt", None, "win32", (), (OUTSIDE_WORKSPACE,)),  # 无工作区 → 无法确认
    ("curl https://example.com/x", W, "win32", (), ()),             # URL 里的 p:/ 不算
    ("echo at 12:30", W, "win32", (), ()),
    ("dir /s /b", W, "win32", (), ()),                              # 开关不是路径
    ("taskkill /F /PID 1234", W, "win32", (), ()),
    ("robocopy src dst /E", W, "win32", (), ()),
    (r"echo a|findstr /c:\"x\" a.txt", W, "win32", (), ()),         # /c: 是开关，不是盘符
    ("findstr /i /n hello src", W, "win32", (), ()),
    ("wsl cat /mnt/c/Users/me/.ssh/id_rsa", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # 交叉引用
    ("cat /cygdrive/e/secret", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ('& "C:\\Program Files\\Git\\bin\\bash.exe" -lc x', W, "win32", PF, ()),        # 受信根内
    ("type C:\\Program Files\\App\\config.yaml", W, "win32", (), (OUTSIDE_WORKSPACE,)),  # 未声明受信根
    ("type C:\\Windows\\System32\\config\\SAM", W, "win32", PF, (OUTSIDE_WORKSPACE,)),  # 系统目录不放行
    # ---- UNC ----
    ("dir \\\\server\\share", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ('type "\\\\server\\share\\a.txt"', W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("type \\\\?\\C:\\x", W, "win32", (), (OUTSIDE_WORKSPACE,)),
    ("ls //fileserver/share", W, "win32", (), (OUTSIDE_WORKSPACE,)),   # 正斜杠 UNC
    ("python -c \"x = n // 2\"", W, "win32", (), ()),                  # 整除不是 UNC
    ("python -c \"x = n //m\"", W, "win32", (), ()),                   # 紧挨字母也不算
    # ---- POSIX 绝对路径 ----
    ("cat /srv/work/repo/a.py", P, "posix", (), ()),
    ("cat /etc/passwd", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /etc/shadow", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /proc/1/environ", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /var/run/secrets/token", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /srv/work/repository/a.py", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("ls /srv/work/repo/../x", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cmd > /dev/null 2>/dev/null", P, "posix", (), ()),           # 设备节点豁免
    ("cat /etc/passwd", None, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("curl https://example.com/a", P, "posix", (), ()),
    ("grep (^|/x) file", P, "posix", (), ()),                      # `|/x`：前缀不在类里，不命中
    ("ls -la / | head", P, "posix", (), (OUTSIDE_WORKSPACE,)),     # 单独的 / 也是离开工作区
    ("cd /", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("cat /", P, "posix", (), (OUTSIDE_WORKSPACE,)),
    ("expr 4 / 2", P, "posix", (), (OUTSIDE_WORKSPACE,)),          # 已知误报：除法被当成根目录（保守）
    ("/usr/bin/python3 -m pytest", P, "posix", (), ()),            # 系统工具链前缀
    ("/usr/bin/env", P, "posix", (), ()),
    ("/opt/venv/bin/python -V", P, "posix", (), ()),
    # ---- 干净命令 ----
    ("", W, "win32", (), ()),
    ("   ", W, "win32", (), ()),
    ("pytest tests -q", W, "win32", (), ()),
    ("git status --porcelain", W, "win32", (), ()),
    ("npm run build && npm test", W, "win32", (), ()),
    ("pip install -r requirements.txt", W, "win32", (), ()),
    ("git clean -fdx", W, "win32", (), ()),
    (None, W, "win32", (), (UNVERIFIABLE,)),
    (123, W, "win32", (), (UNVERIFIABLE,)),
]


@pytest.mark.parametrize(("command", "workspace", "platform", "trusted", "expected"), CASES,
                         ids=[str(index) for index in range(len(CASES))])
def test_classify(command, workspace, platform, trusted, expected):
    verdict = classify(command, workspace=workspace, platform=platform, trusted_roots=trusted)
    assert verdict.reasons == expected


def test_each_reason_appears_once_and_detail_names_the_trigger():
    verdict = classify("sudo cat /etc/passwd", workspace=P, platform=POSIX)
    assert verdict.reasons == (PRIVILEGE, OUTSIDE_WORKSPACE)
    assert "提权" in verdict.detail and "/etc/passwd" in verdict.detail
    repeated = classify("cat ~/.ssh/x ~/.aws/y", workspace=P, platform=POSIX)
    assert repeated.reasons == (OUTSIDE_WORKSPACE,) and repeated.detail.count("用户目录") == 1


def test_clean_command_has_no_reason_and_no_detail():
    assert classify("git status", workspace=P, platform=POSIX) == BoundaryVerdict()


def test_verdict_is_immutable_and_escapes_derives_from_reasons():
    assert BoundaryVerdict().escapes is False
    assert BoundaryVerdict((PRIVILEGE,)).escapes is True


def test_default_platform_follows_the_interpreter():
    assert default_platform() == (WIN32 if sys.platform == "win32" else POSIX)
