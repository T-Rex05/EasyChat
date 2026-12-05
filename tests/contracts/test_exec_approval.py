"""命令审批的 Web 契约：SSE 帧、待决议查询、本人决议；未启用时保持旧行为。"""
from __future__ import annotations

import threading

import httpx
import pytest
from fastapi import FastAPI

from backend.modules.assistant.api import AssistantService
from backend.modules.assistant.compat import build_assistant_compat_router
from backend.modules.assistant.routes import build_web_chat_router
from backend.runtime.approvals import ApprovalBroker
from backend.runtime.contracts import RuntimeEvent
from backend.shared.errors import AppError
from tests.support.rig import make_rig


async def _rig(tmp_path, *, broker: ApprovalBroker | None = None):
    rig = make_rig(tmp_path, seed_access=True)
    rig.assistant = AssistantService(rig.db, runtime=rig.runtime, models=None,
                                     access=rig.access, approvals=broker)
    await rig.assistant.start()
    return rig


def _client(rig) -> httpx.AsyncClient:
    app = FastAPI()

    @app.exception_handler(AppError)
    async def handle(_: object, exc: AppError):
        from fastapi.responses import JSONResponse

        return JSONResponse(exc.to_payload(), status_code=exc.http_status)

    app.include_router(build_web_chat_router(
        rig.assistant, rig.access.authenticate_token, rig.access.consume_sse_ticket))
    app.include_router(build_assistant_compat_router(rig.access.authenticate_token, rig.assistant))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                             base_url="http://test")


def _headers(rig, user) -> dict:
    return {"Authorization": f"Bearer {rig.access.create_token(user.user_id, f'u{user.user_id}', user.role)}"}


async def _read_sse(rig, client: httpx.AsyncClient, user, thread_id: str) -> str:
    async with client.stream("GET", "/chat/stream", params={
        "message": "推送分支", "thread_id": thread_id, "client_msg_id": "approval-1",
    }, headers=_headers(rig, user)) as response:
        return "".join([chunk async for chunk in response.aiter_text()])


def _request_in_thread(run, command: str = "git push --force"):
    box: dict = {}
    thread = threading.Thread(target=lambda: box.setdefault("choice", run.request(command, "force push")),
                              daemon=True)
    thread.start()
    return thread, box


async def test_approval_events_become_sse_frames(tmp_path):
    rig = await _rig(tmp_path)
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        session = await rig.assistant.create_session(user)
        rig.runtime.script_events([
            RuntimeEvent("approval_requested", {
                "approval_id": "ap1", "run_id": "run-1", "session_id": session,
                "command": "git push --force", "description": "force push",
                "timeout_seconds": 120.0, "expires_at": 1.0}),
            RuntimeEvent("approval_resolved", {
                "approval_id": "ap1", "run_id": "run-1", "session_id": session,
                "decision": "allow-once", "reason": "user"}),
            RuntimeEvent("completed", {"result": {"final_response": "已推送", "completed": True}}),
        ])
        async with _client(rig) as client:
            body = await _read_sse(rig, client, user, session)
        assert '"type": "exec_approval_request"' in body and '"approval_id": "ap1"' in body
        assert '"command": "git push --force"' in body
        assert '"type": "exec_approval_resolved"' in body and '"reason": "user"' in body
        assert '"type": "chat_complete"' in body
    finally:
        await rig.aclose()


async def test_without_broker_endpoints_keep_legacy_behaviour(tmp_path):
    rig = await _rig(tmp_path)                       # approvals=None：默认部署
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        session = await rig.assistant.create_session(user)
        async with _client(rig) as client:
            headers = _headers(rig, user)
            pending = await client.get("/chat/exec-approval/pending", params={"thread_id": session},
                                       headers=headers)
            assert pending.status_code == 200 and pending.json()["pending"] is False
            blank = await client.get("/chat/exec-approval/pending", headers=headers)
            assert blank.json() == {"pending": False, "thread_id": ""}
            resolved = await client.post("/chat/exec-approval", headers=headers, json={
                "thread_id": session, "approval_id": "ap1", "decision": "allow-once"})
            assert resolved.status_code == 503                        # 未启用：明确不可用
    finally:
        await rig.aclose()


async def test_owner_resolves_pending_approval_for_their_session(tmp_path):
    broker = ApprovalBroker(timeout_seconds=30)
    rig = await _rig(tmp_path, broker=broker)
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        session = await rig.assistant.create_session(user)
        run = broker.bind(run_id="run-1", session_id=session, owner_id=user.user_id, source="web")
        thread, box = _request_in_thread(run)
        async with _client(rig) as client:
            headers = _headers(rig, user)
            pending = (await client.get("/chat/exec-approval/pending", params={"thread_id": session},
                                        headers=headers)).json()
            assert pending["pending"] is True and pending["command"] == "git push --force"
            assert "owner_id" not in pending

            bad = await client.post("/chat/exec-approval", headers=headers, json={
                "thread_id": session, "approval_id": pending["approval_id"], "decision": "always"})
            assert bad.status_code == 422                          # 不存在「永久允许」
            assert thread.is_alive() and broker.pending_count() == 1   # 被拒绝的决议不释放等待

            ok = await client.post("/chat/exec-approval", headers=headers, json={
                "thread_id": session, "approval_id": pending["approval_id"], "decision": "allow-once"})
            assert ok.status_code == 200 and ok.json() == {
                "ok": True, "approval_id": pending["approval_id"], "decision": "allow-once"}
        thread.join(5)
        assert box["choice"] == "once"
    finally:
        broker.close()
        await rig.aclose()


async def test_approval_is_invisible_to_other_users_and_other_threads(tmp_path):
    broker = ApprovalBroker(timeout_seconds=30)
    rig = await _rig(tmp_path, broker=broker)
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        other = rig.seed_user(role="user", grants=("chat.use",))
        session = await rig.assistant.create_session(user)
        other_thread = await rig.assistant.create_session(user)      # 同一 owner 的另一个会话
        run = broker.bind(run_id="run-1", session_id=session, owner_id=user.user_id, source="web")
        thread, box = _request_in_thread(run)
        async with _client(rig) as client:
            foreign = (await client.get("/chat/exec-approval/pending", params={"thread_id": session},
                                        headers=_headers(rig, other)))
            assert foreign.status_code == 404                          # 他人会话：不泄露存在性
            wrong_thread = await client.post("/chat/exec-approval", headers=_headers(rig, user), json={
                "thread_id": other_thread, "approval_id": broker.pending_for_session(user.user_id, session).approval_id,
                "decision": "allow-once"})
            assert wrong_thread.status_code == 404                    # 会话不符：视为不存在
            assert thread.is_alive() and broker.pending_count() == 1
        broker.cancel_run("run-1")
        thread.join(5)
        assert box["choice"] == "deny"
    finally:
        broker.close()
        await rig.aclose()


async def test_legacy_thread_id_resolves_existing_session_without_creating(tmp_path):
    broker = ApprovalBroker(timeout_seconds=30)
    rig = await _rig(tmp_path, broker=broker)
    try:
        user = rig.seed_user(role="user", grants=("chat.use",))
        legacy = f"{user.user_id}_5"
        await rig.assistant.create_session(user, external_chat_id=legacy)
        async with _client(rig) as client:
            response = await client.get("/chat/exec-approval/pending", params={"thread_id": legacy},
                                        headers=_headers(rig, user))
        assert response.status_code == 200 and response.json()["pending"] is False
        assert len(await rig.assistant.list_sessions(user)) == 1     # 审批查询不新建会话
    finally:
        broker.close()
        await rig.aclose()
