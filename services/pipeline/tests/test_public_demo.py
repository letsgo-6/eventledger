from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient

from app import main as backend


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/v1/settings/reload"),
        ("POST", "/v1/settings/test"),
        ("POST", "/v1/runs"),
        ("POST", "/v1/events/example/override"),
        ("DELETE", "/v1/watches"),
        ("POST", "/v1/live/fetch"),
        ("POST", "/v1/ai/analyze"),
    ],
)
def test_public_demo_forbids_management_requests(monkeypatch, method, path):
    monkeypatch.setenv("EVENTLEDGER_PUBLIC_DEMO", "true")
    monkeypatch.delenv("PIPELINE_API_TOKEN", raising=False)
    response = TestClient(backend.app).request(method, path)
    assert response.status_code == 403
    assert response.json()["code"] == "PUBLIC_DEMO_READ_ONLY"


@pytest.mark.parametrize("enabled", [True, False])
def test_agent_stream_only_uses_offline_archive_in_public_demo(monkeypatch, enabled):
    monkeypatch.setenv("EVENTLEDGER_PUBLIC_DEMO", str(enabled).lower())
    monkeypatch.delenv("PIPELINE_API_TOKEN", raising=False)
    received = {}

    async def stream(**options):
        received.update(options)
        yield "event: done\ndata: {\"ok\":true}\n\n"

    monkeypatch.setattr(backend, "astream_agent_chat", stream)
    response = TestClient(backend.app).post(
        "/v1/agent/chat/stream",
        json={"message": "核对演示档案", "mode": "live", "workflow_id": "live_rumor_check", "use_llm": True},
        headers={"X-Fault-Profile": "SOURCE_TIMEOUT"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: done" in response.text
    if enabled:
        assert received["mode"] == "qa"
        assert received["workflow_id"] == "rumor_vs_official"
        assert received["use_llm"] is False
        assert received["fault_profile"] is None
    else:
        assert received["mode"] == "live"
        assert received["workflow_id"] == "live_rumor_check"
        assert received["use_llm"] is True
        assert received["fault_profile"] == "SOURCE_TIMEOUT"


def test_public_event_question_uses_rules_without_a_provider(monkeypatch):
    monkeypatch.setenv("EVENTLEDGER_PUBLIC_DEMO", "true")
    monkeypatch.delenv("PIPELINE_API_TOKEN", raising=False)
    monkeypatch.setattr(backend, "get_session", lambda: nullcontext(None))
    received = {}

    def ask(_session, **options):
        received.update(options)
        return {"ok": True}

    monkeypatch.setattr(backend, "ask_event_assistant", ask)
    response = TestClient(backend.app).post(
        "/v1/events/example/ask",
        json={"question": "核对证据", "use_llm": True},
    )
    assert response.status_code == 200
    assert received["event_id"] == "example"
    assert received["use_llm"] is False



def test_archive_scope_label_uses_the_configured_case_count():
    from pipeline.realtime_ai import _resolve_project_scope

    cases = ["evt_demo001", "evt_demo002"]
    selected, _, label = _resolve_project_scope(
        {"curated_event_ids": cases}, project_id="all", thscode=None
    )
    assert selected == cases
    assert label == "全部核心档案 (2)"
