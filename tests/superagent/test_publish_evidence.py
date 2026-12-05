"""发布证据契约：verified 只在验证通过时记录；验证内容与发布内容绑定；未验证的草稿明示。"""
from __future__ import annotations

import json
import shutil

import pytest

from backend.modules.superagent import worker as worker_module
from backend.modules.superagent.contracts import CK_CODED, CK_VERIFIED, TASK_BLOCKED, TASK_SUCCEEDED
from backend.modules.superagent.verification import VerifyResult, working_tree_id
from backend.modules.superagent.worker import _run_git
from tests.superagent.fakes import FakeGit, FakePRClient, FakeRunner, make_outcome
from tests.superagent.test_superagent_service import HEAD1, HEAD2, _rig_with_worker, _wire

VERIFY_PROFILE = json.dumps([{"name": "tests", "command": "pytest -q"}])


def _fake_verification(monkeypatch, *, passed: bool) -> None:
    """替换 worker 看到的 run_verification：不执行命令，直接给出配置了且通过/失败的结果。"""

    async def fake(**kwargs):
        return VerifyResult(
            passed=passed, configured=True, head_sha=kwargs["head_sha"],
            commands=[{"name": "tests", "command": "pytest -q", "exit_code": 0 if passed else 1,
                       "elapsed_seconds": 0.2, "timed_out": False, "required": True, "log": "tests.log"}],
            artifacts_dir=str(kwargs["artifacts_dir"]),
            failure_reason="" if passed else "验证命令失败：tests（exit 1）",
        )

    monkeypatch.setattr(worker_module, "run_verification", fake)


async def _run_task(rig, monkeypatch, *, passed: bool, trees=None, allow_unverified=None):
    """配置验证命令 → 跑一次任务。返回 (service, task, git, pr_client)。"""
    service, admin, user, worker, _ = await _rig_with_worker(rig)
    service.update_settings(admin, verify_profile=VERIFY_PROFILE)
    if allow_unverified is not None:
        service.update_settings(admin, allow_unverified_draft=allow_unverified)
    _fake_verification(monkeypatch, passed=passed)
    task = service.create_task(user, title="t", requirement="r")
    pr_client = FakePRClient()
    git = FakeGit(status=" M app.py\n", heads=[HEAD1, HEAD1, HEAD1, HEAD2],
                  trees=list(trees or ["d" * 40]))
    _wire(worker, git=git, runner=FakeRunner(make_outcome("done")), pr=pr_client)
    assert await worker.tick() == 1
    return service, task, git, pr_client


def _receipts(service, task) -> list:
    attempt = service.repo.attempts_for_task(task.task_id)[0]
    return service.repo.receipts_for_attempt(attempt.attempt_id)


async def test_passed_verification_is_recorded_with_content_tree(rig, monkeypatch) -> None:
    service, task, git, _ = await _run_task(rig, monkeypatch, passed=True)
    assert service.task(task.task_id).status == TASK_SUCCEEDED
    receipts = _receipts(service, task)
    assert [r.checkpoint for r in receipts] == [
        "prepared", "coded", "verified", "push_intent", "pushed", "pr_intent", "pr_created"]
    verified = next(r for r in receipts if r.checkpoint == CK_VERIFIED)
    evidence = json.loads(verified.evidence_json)
    assert evidence["kind"] == "commands" and evidence["tree_sha"] == "d" * 40
    assert evidence["commands"][0]["exit_code"] == 0
    assert evidence["head_sha"] == verified.head_sha == HEAD1
    # 内容指纹算了两次：验证通过后一次、控制端提交后一次
    assert [c for c in git.calls if c[0] == "write-tree"] == [("write-tree",), ("write-tree",)]
    assert git.calls.count(("add", "-A", "--", ".")) == 2


async def test_failed_verification_never_counts_as_verified_even_if_draft_is_allowed(
        rig, monkeypatch) -> None:
    service, task, git, pr_client = await _run_task(rig, monkeypatch, passed=False)  # 默认允许未验证草稿
    assert service.task(task.task_id).status == TASK_SUCCEEDED          # 按策略发布草稿……
    assert CK_VERIFIED not in [r.checkpoint for r in _receipts(service, task)]   # ……但账本不记 verified
    assert "验证未通过" in pr_client.created[0]["body"]                   # ……且 PR 正文明示
    assert not any(c[0] == "write-tree" for c in git.calls)             # 没有通过，就没有可绑定的内容


async def test_failed_verification_blocks_when_unverified_drafts_are_disallowed(
        rig, monkeypatch) -> None:
    service, task, git, _ = await _run_task(rig, monkeypatch, passed=False, allow_unverified=False)
    assert service.task(task.task_id).status == TASK_BLOCKED
    attempt = service.repo.attempts_for_task(task.task_id)[0]
    assert attempt.error_code == "verification_failed"
    assert attempt.checkpoint == CK_CODED                              # 没有证据就不推进
    assert CK_VERIFIED not in [r.checkpoint for r in _receipts(service, task)]
    assert not any(command[0] == "push" for command in git.calls)


async def test_content_changed_after_verification_is_not_published(rig, monkeypatch) -> None:
    service, task, git, pr_client = await _run_task(
        rig, monkeypatch, passed=True, trees=["d" * 40, "9" * 40])   # 提交后的指纹与验证时不同
    assert service.task(task.task_id).status == TASK_BLOCKED
    attempt = service.repo.attempts_for_task(task.task_id)[0]
    assert attempt.error_code == "content_changed_after_verification"
    assert "push_intent" not in [r.checkpoint for r in _receipts(service, task)]
    assert not any(command[0] == "push" for command in git.calls)     # 没有推送
    assert pr_client.created == []                                    # 也没有建 PR


@pytest.mark.skipif(shutil.which("git") is None, reason="需要 git")
async def test_working_tree_id_equals_committed_tree_and_detects_drift(tmp_path) -> None:
    async def git(cwd, *args):
        code, out, err = await _run_git(cwd, 60.0, (), {}, *args)
        assert code == 0, err
        return out.strip()

    async def runner(cwd, git_args, env_extra, timeout, *args):       # 默认 runner 的注入式适配
        return await _run_git(cwd, timeout, git_args, env_extra, *args)

    repo = tmp_path / "repo"
    repo.mkdir()
    await git(repo, "init", "-q", "-b", "main")
    await git(repo, "config", "user.name", "t")
    await git(repo, "config", "user.email", "t@t.local")
    (repo / "tracked.txt").write_text("one\n", encoding="utf-8")
    await git(repo, "add", "tracked.txt")
    await git(repo, "commit", "-q", "-m", "base")
    # 代理的工作：改已跟踪文件、加未跟踪文件、加被忽略的文件
    (repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    (repo / "tracked.txt").write_text("one\ntwo\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "new.py").write_text("print('x')\n", encoding="utf-8")
    (repo / "__pycache__").mkdir()
    (repo / "__pycache__" / "c.pyc").write_bytes(b"\x00")

    status_before = await git(repo, "status", "--porcelain")
    fingerprint = await working_tree_id(runner, workspace=repo)
    assert await git(repo, "status", "--porcelain") == status_before   # 真实索引未被触碰
    assert await git(repo, "diff", "--cached", "--name-only") == ""

    await git(repo, "add", "-A")                                       # 控制端提交
    await git(repo, "commit", "-q", "-m", "agent work")
    assert await git(repo, "rev-parse", "HEAD^{tree}") == fingerprint  # 发布的内容 == 指纹

    (repo / "src" / "new.py").write_text("print('changed')\n", encoding="utf-8")
    assert await working_tree_id(runner, workspace=repo) != fingerprint  # 验证之后再改 → 不等


@pytest.mark.skipif(shutil.which("git") is None, reason="需要 git")
async def test_real_git_runner_delivers_environment_to_the_subprocess(tmp_path) -> None:
    """_run_git 必须把 env_extra 传给子进程：凭据 helper 与 GIT_INDEX_FILE 都依赖它。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    code, _, err = await _run_git(repo, 60.0, (), {}, "init", "-q", "-b", "main")
    assert code == 0, err
    code, out, err = await _run_git(repo, 60.0, (), {
        "GIT_COMMITTER_NAME": "Probe", "GIT_COMMITTER_EMAIL": "probe@example.com",
    }, "var", "GIT_COMMITTER_IDENT")
    assert code == 0, err
    assert "Probe <probe@example.com>" in out                 # 没传 env 时这里会是全局配置里的身份
