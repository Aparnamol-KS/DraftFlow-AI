import json
import logging
import os
import re
from io import BytesIO
from threading import Event
from types import SimpleNamespace

import httpx
import pytest
from docx import Document
from fastapi.testclient import TestClient

from app import document, graph_agent, llm_client, main
from app.agent import generate_plan
from app.schemas import DocumentPlan


PLAN = {
    "title": "Onboarding Guide",
    "document_type": "Guide",
    "assumptions": ["Examples are illustrative."],
    "sections": ["Introduction", "Next steps"],
    "tasks": [
        {"id": "draft", "description": "Write the onboarding guide", "action": "draft_content"},
        {"id": "review", "description": "Review the guide", "action": "review_content"},
        {"id": "export", "description": "Export the guide", "action": "create_document"},
    ],
}
REQUEST = "Write an onboarding guide."
APPROVED = '{"passed": true, "feedback": ""}'
REJECTED = '{"passed": false, "feedback": "Address the next steps."}'
INITIAL = "# Introduction\nFirst draft"
REVISED = "# Next steps\nRevised draft"


def completion(content=INITIAL, finish_reason="stop"):
    return SimpleNamespace(choices=[
        SimpleNamespace(finish_reason=finish_reason, message=SimpleNamespace(content=content))
    ])


@pytest.fixture
def script_provider(monkeypatch):
    def script(*responses):
        queue = iter(responses)
        calls = []

        def fake_create(**kwargs):
            calls.append(kwargs)
            assert "tools" not in kwargs
            item = next(queue)
            if isinstance(item, Exception):
                raise item
            return completion(item) if isinstance(item, str) else item

        monkeypatch.setattr(llm_client.client.chat.completions, "create", fake_create)
        return calls

    return script


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(document, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(main, "OUTPUT_DIR", tmp_path)
    with TestClient(main.app, base_url="http://localhost") as client:
        yield client


def test_successful_generation_and_download(api, script_provider):
    calls = script_provider(json.dumps(PLAN), INITIAL, APPROVED)
    response = api.post("/agent", json={"request": f"  {REQUEST}  "})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["stage"] == "create_document"
    assert body["title"] == PLAN["title"]
    assert body["document_plan"] == PLAN
    assert body["review"] == {"draft_version": 1, "outcome": "passed"}
    assert body["revision_number"] == 0
    assert [task["action"] for task in body["plan"]] == [
        "draft_content", "review_content", "create_document",
    ]
    assert len(calls) == 3
    assert calls[1]["messages"][1]["content"].startswith(f"Request: {REQUEST}\n")
    assert INITIAL not in response.text
    assert re.fullmatch(r"/documents/[0-9a-f]{32}", body["document_url"])
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Correlation-ID"])

    download = api.get(body["document_url"])
    assert download.status_code == 200
    assert download.headers["content-disposition"] == 'attachment; filename="Onboarding_Guide.docx"'
    assert download.headers["cache-control"] == "no-store"
    rendered = Document(BytesIO(download.content))
    assert "First draft" in [paragraph.text for paragraph in rendered.paragraphs]
    partial = api.get(body["document_url"], headers={"Range": "bytes=0-3"})
    assert partial.status_code == 206
    assert partial.content == download.content[:4]


def test_failed_review_then_successful_revision(api, script_provider):
    calls = script_provider(json.dumps(PLAN), INITIAL, REJECTED, REVISED, APPROVED)
    response = api.post("/agent", json={"request": REQUEST})
    assert response.status_code == 200
    body = response.json()
    assert body["revision_number"] == 1
    assert body["review"] == {"draft_version": 2, "outcome": "passed"}
    reviews = [event for event in body["stages"] if event["stage"] == "review_content"]
    assert [(event["draft_version"], event["review_outcome"]) for event in reviews] == [
        (1, "failed"), (2, "passed"),
    ]
    assert INITIAL in calls[2]["messages"][1]["content"]
    assert REVISED in calls[4]["messages"][1]["content"]
    assert INITIAL not in calls[4]["messages"][1]["content"]


@pytest.mark.parametrize("last_review", [REJECTED, APPROVED])
def test_review_budget_and_latest_draft(api, script_provider, tmp_path, last_review):
    calls = script_provider(
        json.dumps(PLAN), INITIAL, REJECTED, REVISED, REJECTED, "Third draft", last_review,
    )
    response = api.post("/agent", json={"request": REQUEST})
    assert response.status_code == 200
    body = response.json()
    assert body["revision_number"] == graph_agent.MAX_REVISIONS == 2
    assert body["draft_version"] == 3
    assert body["review"]["draft_version"] == 3
    assert "Third draft" in calls[-1]["messages"][1]["content"]
    assert len(calls) == 7
    if last_review == APPROVED:
        assert body["status"] == "completed"
        assert body["review"]["outcome"] == "passed"
        assert body["document_url"]
    else:
        assert body["status"] == "needs_attention"
        assert body["stage"] == "review_content"
        assert body["review"]["outcome"] == "failed"
        assert body["document_url"] is None
        assert list(tmp_path.iterdir()) == []


def test_export_rejects_stale_passing_review():
    state = {
        "content": REVISED,
        "draft_version": 2,
        "reviewed_version": 1,
        "review": graph_agent.ReviewVerdict(passed=True, feedback=""),
    }
    with pytest.raises(RuntimeError, match="missing a review"):
        graph_agent.create_document(state)


def test_separate_invocations_reset_draft_version(api, script_provider):
    script_provider(
        json.dumps(PLAN), INITIAL, REJECTED, REVISED, APPROVED,
        json.dumps(PLAN), INITIAL, APPROVED,
    )
    first = api.post("/agent", json={"request": REQUEST}).json()
    second = api.post("/agent", json={"request": REQUEST}).json()
    assert first["draft_version"] == 2
    assert second["draft_version"] == 1
    assert second["revision_number"] == 0
    assert len(second["stages"]) == 3


@pytest.mark.parametrize("stage_index", [0, 1, 2, 3, 4], ids=[
    "planning", "drafting", "initial-review", "revision", "revised-review",
])
@pytest.mark.parametrize("failure, expected", [("timeout", 504), ("rate_limit", 503)])
def test_provider_failures_through_api(api, script_provider, caplog, stage_index, failure, expected):
    request = httpx.Request("POST", "https://example.invalid/provider")
    if failure == "timeout":
        error = llm_client.APITimeoutError(request)
    else:
        response = httpx.Response(429, request=request, headers={"x-request-id": "test-id"})
        error = llm_client.APIStatusError("private provider details", response=response, body=None)
    previous = [json.dumps(PLAN), INITIAL, REJECTED, REVISED][:stage_index]
    calls = script_provider(*previous, error)

    response = api.post("/agent", json={"request": REQUEST})

    assert response.status_code == expected
    assert len(calls) == stage_index + 1
    assert "private provider details" not in response.text
    assert "private provider details" not in caplog.text


def test_graph_preserves_provider_error_metadata(script_provider):
    request = httpx.Request("POST", "https://example.invalid/provider")
    response = httpx.Response(429, request=request)
    error = llm_client.APIStatusError("private provider details", response=response, body=None)
    error.request_id = "test-id"
    script_provider(INITIAL, error)

    with pytest.raises(llm_client.LLMProviderError) as failure:
        graph_agent.execute_graph(REQUEST, DocumentPlan.model_validate(PLAN))

    assert failure.value.status_code == 429
    assert failure.value.request_id == "test-id"
    assert failure.value.retryable is True
    assert failure.value.__cause__ is error


@pytest.mark.parametrize("bad_completion", [
    SimpleNamespace(choices=[]), SimpleNamespace(choices="malformed"),
    completion(" "), completion(None), completion("unfinished", "length"),
    completion("unexpected", "tool_calls"),
    completion(["unexpected content shape"]), completion("x" * 64_001),
    llm_client.APIResponseValidationError(
        httpx.Response(200, request=httpx.Request("POST", "https://example.invalid")),
        {"private": "provider response"},
    ),
])
def test_invalid_completion_is_upstream_failure(api, script_provider, bad_completion):
    script_provider(json.dumps(PLAN), bad_completion)
    response = api.post("/agent", json={"request": REQUEST})
    assert response.status_code == 502
    assert response.json() == {"detail": "The AI provider returned an unusable response."}


def test_groq_json_mode_validation_error_recovers(api, script_provider, caplog):
    response = httpx.Response(400, request=httpx.Request("POST", "https://example.invalid"))
    error = llm_client.APIStatusError(
        "Private provider error", response=response,
        body={"error": {"code": "json_validate_failed", "failed_generation": "private output"}},
    )
    calls = script_provider(json.dumps(PLAN), INITIAL, error, APPROVED)
    assert api.post("/agent", json={"request": REQUEST}).status_code == 200
    assert calls[-1]["max_completion_tokens"] == 4000
    assert "provider_json_validation" in caplog.text
    assert "Private provider error" not in caplog.text
    assert "private output" not in caplog.text


@pytest.mark.parametrize("review", [
    "invalid JSON", '{"passed": "true", "feedback": ""}',
    '{"passed": false, "feedback": " "}', '{"passed": true, "feedback": "", "extra": 1}',
    '{"passed": true}', '[]',
])
def test_invalid_review_stops_workflow(api, script_provider, tmp_path, review):
    calls = script_provider(json.dumps(PLAN), INITIAL, review, review)
    response = api.post("/agent", json={"request": REQUEST})
    assert response.status_code == 502
    assert len(calls) == 4
    assert list(tmp_path.iterdir()) == []


def test_planning_validation_recovers(script_provider):
    invalid = {**PLAN, "title": "  ", "tasks": PLAN["tasks"][::-1]}
    calls = script_provider(json.dumps(invalid), json.dumps(PLAN))
    assert generate_plan(REQUEST).model_dump() == PLAN
    assert len(calls) == 2
    assert "failed Pydantic validation" in calls[1]["messages"][1]["content"]


def test_planning_validation_failure_is_bounded(api, script_provider):
    calls = script_provider("invalid plan", "still invalid")
    response = api.post("/agent", json={"request": REQUEST})
    assert response.status_code == 502
    assert len(calls) == 2
    assert "still invalid" not in response.text


@pytest.mark.parametrize("request_text", ["     ", "x" * 5001])
def test_invalid_request_does_not_echo_input(api, script_provider, request_text):
    calls = script_provider()
    response = api.post("/agent", json={"request": request_text})
    assert response.status_code == 422
    assert "input" not in response.json()["detail"][0]
    assert calls == []


def test_internal_error_does_not_expose_details(api, script_provider, monkeypatch, caplog):
    script_provider(json.dumps(PLAN), INITIAL, APPROVED)

    def fail_export(**kwargs):
        raise OSError("private filesystem details")

    monkeypatch.setattr(graph_agent, "create_docx", fail_export)
    response = api.post("/agent", json={"request": REQUEST})
    assert response.status_code == 500
    assert response.json() == {"detail": "Document generation failed internally."}
    assert "private filesystem details" not in caplog.text


def test_health(api):
    assert api.get("/health").json() == {"status": "healthy"}


def test_download_boundaries(api, tmp_path):
    outside = tmp_path.parent / "outside.docx"
    outside.write_bytes(b"private outside content")
    os.link(outside, tmp_path / "Linked.docx")
    (tmp_path / "Legacy.docx").write_bytes(b"legacy")

    assert api.get("/documents/Legacy.docx").content == b"legacy"
    assert api.get("/documents/Linked.docx").status_code == 404
    assert api.get("/documents/" + "0" * 32).status_code == 404
    assert api.get("/documents/not-an-id").status_code == 400
    for path in ("%2e%2e%2foutside.docx", "%2e%2e%5coutside.docx", "C:%5coutside.docx"):
        result = api.get(f"/documents/{path}")
        assert result.status_code in (400, 404)
        assert outside.read_bytes() not in result.content
    assert api.get("/documents/Legacy.docx", headers={"Host": "external.invalid"}).status_code == 400


def test_deadline_keeps_blocked_provider_in_capacity(api, monkeypatch, tmp_path):
    runner = main.GenerationRunner(capacity=1, timeout=0.25)
    monkeypatch.setattr(main, "runner", runner)
    started = Event()
    release = Event()
    calls = []

    def blocked_create(**kwargs):
        calls.append(kwargs)
        started.set()
        assert release.wait(timeout=5)
        return completion(json.dumps(PLAN))

    monkeypatch.setattr(llm_client.client.chat.completions, "create", blocked_create)
    try:
        first = api.post("/agent", json={"request": REQUEST})
        assert started.is_set()
        assert first.status_code == 504
        assert first.json()["detail"]["code"] == "generation_deadline_exceeded"
        second = api.post("/agent", json={"request": REQUEST})
        assert second.status_code == 503
        assert second.json()["detail"]["code"] == "generation_capacity_exceeded"
        assert len(calls) == 1
        assert 0 < calls[0]["timeout"] <= 0.25

        release.set()
        runner.executor.submit(lambda: None).result(timeout=5)
        assert list(tmp_path.iterdir()) == []
        assert len(calls) == 1
        monkeypatch.setattr(llm_client.client.chat.completions, "create", lambda **_: completion("bad"))
        assert api.post("/agent", json={"request": REQUEST}).status_code == 502
    finally:
        release.set()
        runner.executor.shutdown()


def test_stage_logs_share_server_id_without_sensitive_values(api, script_provider, caplog, tmp_path):
    secret = "secret-token-xyz"
    prompt = "Sensitive prompt value"
    body = "Private document body"
    title = "Confidential document title"
    script_provider(json.dumps({**PLAN, "title": title}), body, APPROVED)

    with caplog.at_level(logging.DEBUG):
        response = api.post("/agent", json={"request": prompt}, headers={"X-Correlation-ID": secret})

    assert response.status_code == 200
    request_id = response.headers["X-Correlation-ID"]
    records = [record for record in caplog.records if hasattr(record, "correlation_id")]
    assert {record.correlation_id for record in records} == {request_id}
    assert [(record.stage, record.event) for record in records if record.event == "started"] == [
        ("planning", "started"), ("draft_content", "started"),
        ("review_content", "started"), ("create_document", "started"),
    ]
    for value in (secret, prompt, body, title, str(tmp_path)):
        assert value not in caplog.text
