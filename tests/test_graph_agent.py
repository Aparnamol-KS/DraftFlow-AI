import json
from io import BytesIO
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
    with TestClient(main.app) as client:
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

    download = api.get(body["document_url"])
    assert download.status_code == 200
    assert "attachment" in download.headers["content-disposition"]
    rendered = Document(BytesIO(download.content))
    assert "First draft" in [paragraph.text for paragraph in rendered.paragraphs]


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
])
def test_invalid_completion_is_upstream_failure(api, script_provider, bad_completion):
    script_provider(json.dumps(PLAN), bad_completion)
    response = api.post("/agent", json={"request": REQUEST})
    assert response.status_code == 502
    assert response.json() == {"detail": "The AI provider returned an unusable response."}


@pytest.mark.parametrize("review", [
    "invalid JSON", '{"passed": "true", "feedback": ""}',
    '{"passed": false, "feedback": " "}', '{"passed": true, "feedback": "", "extra": 1}',
])
def test_invalid_review_stops_workflow(api, script_provider, tmp_path, review):
    calls = script_provider(json.dumps(PLAN), INITIAL, review)
    response = api.post("/agent", json={"request": REQUEST})
    assert response.status_code == 502
    assert len(calls) == 3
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
