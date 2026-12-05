"""superagent 检查点证据回执：无证据不推进、回执与检查点同事务、内容寻址。"""
from __future__ import annotations

import hashlib
import json

import pytest

from backend.modules.superagent.contracts import CK_CODED, CK_PREPARED, CK_VERIFIED
from tests.superagent.test_superagent_service import HEAD1, HEAD2, _rig_with_worker

MISSING_ATTEMPT_ID = "sat_" + "0" * 32


async def _claimed_attempt(rig):
    """建任务并由仓储认领，得到一条 running 的 attempt（不启动 worker）。"""
    service, _, user, _, _ = await _rig_with_worker(rig)
    service.create_task(user, title="t", requirement="r")
    claimed = service.repo.claim_next_task()
    assert claimed is not None
    return service, claimed[1]


async def test_checkpoint_cannot_advance_without_evidence(rig) -> None:
    service, attempt = await _claimed_attempt(rig)
    with pytest.raises(ValueError, match="证据"):
        service.repo.advance_checkpoint(attempt.attempt_id, CK_PREPARED, evidence={})
    with pytest.raises(ValueError, match="未知检查点"):
        service.repo.advance_checkpoint(attempt.attempt_id, "done", evidence={"x": 1})
    assert service.repo.get_attempt(attempt.attempt_id).checkpoint == ""
    assert service.repo.receipts_for_attempt(attempt.attempt_id) == []


async def test_advance_writes_checkpoint_and_receipt_together(rig) -> None:
    service, attempt = await _claimed_attempt(rig)
    evidence = {"base_sha": HEAD1, "comparison_ref": "origin/main", "workspace_key": "k"}
    assert service.repo.advance_checkpoint(
        attempt.attempt_id, CK_PREPARED, head_sha=HEAD1, evidence=evidence) is True
    stored = service.repo.get_attempt(attempt.attempt_id)
    assert (stored.checkpoint, stored.head_sha) == (CK_PREPARED, HEAD1)
    receipts = service.repo.receipts_for_attempt(attempt.attempt_id)
    assert [(r.checkpoint, r.head_sha, r.task_id) for r in receipts] == [
        (CK_PREPARED, HEAD1, attempt.task_id)]
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert receipts[0].evidence_json == canonical
    assert receipts[0].evidence_sha256 == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert json.loads(receipts[0].evidence_json) == evidence


async def test_same_checkpoint_may_append_a_receipt_but_never_goes_back(rig) -> None:
    service, attempt = await _claimed_attempt(rig)
    service.repo.advance_checkpoint(attempt.attempt_id, CK_VERIFIED, head_sha=HEAD1,
                                    evidence={"kind": "commands", "passed": True})
    service.repo.advance_checkpoint(attempt.attempt_id, CK_VERIFIED, head_sha=HEAD2,
                                    evidence={"kind": "ledger_replay", "passed": True})
    receipts = service.repo.receipts_for_attempt(attempt.attempt_id)
    assert [(r.checkpoint, r.head_sha) for r in receipts] == [
        (CK_VERIFIED, HEAD1), (CK_VERIFIED, HEAD2)]
    with pytest.raises(ValueError, match="向前"):
        service.repo.advance_checkpoint(attempt.attempt_id, CK_CODED, evidence={"x": 1})
    assert service.repo.get_attempt(attempt.attempt_id).checkpoint == CK_VERIFIED


async def test_missing_attempt_leaves_no_orphan_receipt(rig) -> None:
    service, _ = await _claimed_attempt(rig)
    assert service.repo.advance_checkpoint(MISSING_ATTEMPT_ID, CK_PREPARED, evidence={"x": 1}) is False
    assert service.repo.receipts_for_attempt(MISSING_ATTEMPT_ID) == []


async def test_update_attempt_refuses_to_move_the_checkpoint_directly(rig) -> None:
    service, attempt = await _claimed_attempt(rig)
    with pytest.raises(ValueError, match="advance_checkpoint"):
        service.repo.update_attempt(attempt.attempt_id, checkpoint=CK_PREPARED)
    assert service.repo.get_attempt(attempt.attempt_id).checkpoint == ""
    assert service.repo.receipts_for_attempt(attempt.attempt_id) == []
