import json
from io import BytesIO
from threading import Event
from time import monotonic, sleep

import pytest
from docx import Document
from groq.types.chat import ChatCompletion

from app import llm_client, main
from app.generation import GenerationRunner
from app.runs import RunStore
from app.llm_client import LLMProviderError
from test_graph_agent import (
    APPROVED, INITIAL, PLAN, REJECTED, REQUEST, REVISED, api, completion, script_provider,
)


@pytest.fixture(autouse=True)
def isolated_runs(monkeypatch):
    monkeypatch.setattr(main, "runs", RunStore(capacity=8, ttl=60))


def start(api):
    response = api.post("/runs", json={"request": REQUEST})
    assert response.status_code == 202
    assert response.headers["cache-control"] == "no-store"
    return response.json()["id"]


def wait_for_run(api, run_id, condition=lambda run: run["status"] != "running"):
    end = monotonic() + 8
    while monotonic() < end:
        response = api.get(f"/runs/{run_id}")
        assert response.status_code == 200
        run = response.json()
        if condition(run):
            return run
        sleep(0.01)
    pytest.fail("The run did not reach the requested state.")


def revise(api, run_id, expected_version, instructions="Add a checklist."):
    return api.post(f"/runs/{run_id}/revisions", json={
        "expected_version": expected_version, "instructions": instructions,
    })


def test_run_preview_review_versions_and_export(api, script_provider, caplog):
    script_provider(json.dumps(PLAN), INITIAL, REJECTED, REVISED, APPROVED)
    with caplog.at_level("INFO", logger="uvicorn.error.draftflow"):
        run = wait_for_run(api, start(api))
    assert run["status"] == "completed"
    assert [step["stage"] for step in run["stages"]] == [
        "planning", "draft_content", "review_content", "revise_content", "review_content", "create_document",
    ]
    draft = run["draft"]
    assert draft["markdown"] == REVISED
    assert draft["automatic_revisions"] == 1
    assert draft["revision_count"] == 1
    assert draft["draft_version"] == 2
    assert draft["review"] == {"draft_version": 2, "outcome": "passed", "feedback": ""}
    assert run["stages"][2]["review"]["draft_version"] == 1
    assert run["stages"][1]["description"] == PLAN["tasks"][0]["description"]
    assert run["stages"][3]["automatic_revision"] == 1
    downloaded = api.get(draft["document_url"])
    assert downloaded.status_code == 200
    assert downloaded.headers["content-disposition"].startswith("attachment;")
    assert api.get("/documents/unknown.docx").status_code == 404
    assert "document_path" not in str(run)
    operation_logs = [record for record in caplog.records if getattr(record, "correlation_id", None) == run["correlation_id"]]
    assert operation_logs[0].event == "requested"
    assert operation_logs[-1].event == "completed"
    assert REQUEST not in caplog.text
    assert REVISED not in caplog.text


def test_requested_revision_after_needs_attention(api, script_provider):
    calls = script_provider(
        json.dumps(PLAN), INITIAL, REJECTED, REVISED, REJECTED, REVISED, REJECTED, INITIAL, APPROVED,
    )
    run_id = start(api)
    before = wait_for_run(api, run_id)
    assert before["status"] == "needs_attention"
    assert before["draft"]["draft_version"] == 3
    assert before["draft"]["document_url"] is None
    assert before["draft"]["review"]["feedback"] == "Address the next steps."
    assert revise(api, run_id, 2).json()["detail"]["code"] == "stale_draft_version"
    assert revise(api, run_id, "3").status_code == 422
    assert revise(api, run_id, True).status_code == 422
    assert revise(api, run_id, 0).status_code == 422
    assert revise(api, run_id, 3, "    ").status_code == 422
    assert revise(api, run_id, 3, "a" * 2001).status_code == 422
    assert revise(api, run_id, 3).status_code == 202
    after = wait_for_run(api, run_id)
    assert after["status"] == "completed"
    assert after["draft"]["draft_version"] == 4
    assert after["draft"]["automatic_revisions"] == 0
    assert after["draft"]["review"]["draft_version"] == 4
    assert after["stages"][0]["stage"] == "revise_requested"
    assert "Add a checklist." in calls[-2]["messages"][1]["content"]
    assert "Add a checklist." in calls[-1]["messages"][1]["content"]
    assert revise(api, run_id, 3).status_code == 409


def test_failed_revision_preserves_prior_draft(api, script_provider):
    script_provider(
        json.dumps(PLAN), INITIAL, APPROVED, REVISED,
        LLMProviderError("private-provider-message", retryable=True, error_type="connection"),
    )
    run_id = start(api)
    before = wait_for_run(api, run_id)
    assert revise(api, run_id, 1).status_code == 202
    after = wait_for_run(api, run_id)
    assert after["status"] == "failed"
    assert after["error"]["status_code"] == 502
    assert "private-provider-message" not in str(after)
    assert after["draft"] == before["draft"]
    assert after["stages"][-1]["status"] == "failed"
    assert api.get(after["draft"]["document_url"]).status_code == 200


@pytest.mark.parametrize("failure, category, budget", [
    ('{"passed": true', "invalid_json", 2000),
    ('{"passed": true}', "review_schema", 2000),
    (completion("", "length"), "truncated", 4000),
    (completion(None), "empty_text", 4000),
])
def test_requested_review_recovers(api, script_provider, caplog, failure, category, budget):
    response = ChatCompletion.model_validate({
        "id": "offline", "model": "offline", "created": 0, "object": "chat.completion",
        "choices": [{
            "finish_reason": "stop", "index": 0,
            "message": {"role": "assistant", "content": APPROVED, "reasoning": "private reasoning"},
        }],
        "usage": {"prompt_tokens": 123, "completion_tokens": 30, "total_tokens": 153},
    })
    calls = script_provider(json.dumps(PLAN), INITIAL, APPROVED, REVISED, failure, response)
    run_id = start(api)
    wait_for_run(api, run_id)
    with caplog.at_level("INFO", logger="uvicorn.error.draftflow"):
        assert revise(api, run_id, 1, "Private checklist instructions.").status_code == 202
        after = wait_for_run(api, run_id)
    assert after["status"] == "completed"
    assert after["draft"]["draft_version"] == 2
    assert after["draft"]["review"]["outcome"] == "passed"
    assert [step["stage"] for step in after["stages"]] == [
        "revise_requested", "review_content", "create_document",
    ]
    assert [call["max_completion_tokens"] for call in calls[-2:]] == [2000, budget]
    for call in calls[-2:]:
        assert call["response_format"] == {"type": "json_object"}
        prompt = call["messages"][1]["content"]
        assert REVISED in prompt and "Private checklist instructions." in prompt
    records = [record for record in caplog.records if getattr(record, "event", None) == "review_response"]
    assert [(record.attempt, record.category) for record in records] == [(1, category), (2, "validated")]
    assert all(record.draft_version == 2 and record.operation == "revision" for record in records)
    assert records[1].prompt_tokens == 123
    assert "Private checklist instructions." not in caplog.text
    assert "private reasoning" not in caplog.text
    assert REVISED not in caplog.text
    assert APPROVED not in caplog.text


def test_exhausted_requested_review_preserves_approved_draft(api, script_provider):
    calls = script_provider(
        json.dumps(PLAN), INITIAL, APPROVED, REVISED,
        completion(APPROVED, "length"), '{"passed": true}',
    )
    run_id = start(api)
    before = wait_for_run(api, run_id)
    assert revise(api, run_id, 1).status_code == 202
    after = wait_for_run(api, run_id)
    assert len(calls) == 6
    assert after["status"] == "failed"
    assert after["error"]["message"] == "The AI provider returned an unusable response."
    assert after["draft"] == before["draft"]
    assert after["stages"][-1]["status"] == "failed"
    assert after["stages"][-1]["review"] is None
    assert api.get(after["draft"]["document_url"]).status_code == 200


def test_rejected_requested_review_preserves_approved_draft(api, script_provider):
    script_provider(
        json.dumps(PLAN), INITIAL, APPROVED, REVISED, REJECTED, REVISED, REJECTED, REVISED, REJECTED,
    )
    run_id = start(api)
    before = wait_for_run(api, run_id)
    assert revise(api, run_id, 1).status_code == 202
    after = wait_for_run(api, run_id)
    assert after["status"] == "needs_attention"
    assert after["draft"] == before["draft"]
    assert after["stages"][-1]["review"]["outcome"] == "failed"


@pytest.mark.parametrize("opening", [
    "# **Onboarding Guide** ###\n", "Onboarding Guide\n================\n",
    "**Onboarding Guide**\n\n",
])
def test_preview_and_docx_strip_only_the_opening_title(api, script_provider, opening):
    body = "## Introduction\n\nBody\n\n## Onboarding Guide\n\nSection text"
    calls = script_provider(json.dumps(PLAN), opening + body, "```json\n" + APPROVED + "\n```")
    draft = wait_for_run(api, start(api))["draft"]
    assert draft["markdown"] == body
    assert len(calls) == 3
    rendered = Document(BytesIO(api.get(draft["document_url"]).content))
    assert [(p.text, p.style.name) for p in rendered.paragraphs if p.text == PLAN["title"]] == [
        (PLAN["title"], "Title"), (PLAN["title"], "Heading 2"),
    ]


def test_concurrent_requests_use_the_same_capacity_and_report_live_stage(api, script_provider, monkeypatch):
    monkeypatch.setattr(main, "runner", GenerationRunner(1, 20))
    script_provider(json.dumps(PLAN), INITIAL, APPROVED)
    run_id = start(api)
    wait_for_run(api, run_id)
    entered, release = Event(), Event()
    replies = iter([REVISED, APPROVED])

    def blocked(**_):
        entered.set()
        assert release.wait(10)
        return completion(next(replies))

    monkeypatch.setattr(llm_client.client.chat.completions, "create", blocked)
    try:
        assert revise(api, run_id, 1).status_code == 202
        assert entered.wait(5)
        running = wait_for_run(api, run_id, lambda run: bool(run["stages"]))
        assert running["status"] == "running"
        assert running["stages"][-1]["stage"] == "revise_requested"
        assert running["stages"][-1]["status"] == "running"
        assert running["draft"]["draft_version"] == 1
        assert revise(api, run_id, 1).status_code == 409
        assert api.post("/runs", json={"request": REQUEST}).status_code == 503
        assert api.post("/agent", json={"request": REQUEST}).status_code == 503
    finally:
        release.set()
    assert wait_for_run(api, run_id)["draft"]["draft_version"] == 2


def test_deadline_retains_slot_until_provider_exits(api, monkeypatch):
    active = GenerationRunner(1, 0.5)
    monkeypatch.setattr(main, "runner", active)
    entered, release = Event(), Event()

    def blocked(**_):
        entered.set()
        assert release.wait(10)
        return completion(json.dumps(PLAN))

    monkeypatch.setattr(llm_client.client.chat.completions, "create", blocked)
    try:
        run_id = start(api)
        assert entered.wait(5)
        result = wait_for_run(api, run_id)
        assert result["status"] == "timeout"
        assert result["error"]["status_code"] == 504
        assert result["error"]["code"] == "generation_deadline_exceeded"
        assert result["stages"][0]["status"] == "failed"
        assert api.post("/runs", json={"request": REQUEST}).status_code == 503
    finally:
        release.set()
        active.executor.shutdown(wait=True)
    assert api.get(f"/runs/{run_id}").json() == result


def test_run_limit_expiry_and_request_size(api, script_provider, monkeypatch):
    store = RunStore(capacity=1, ttl=60)
    monkeypatch.setattr(main, "runs", store)
    script_provider(json.dumps(PLAN), INITIAL, APPROVED)
    run_id = start(api)
    run = wait_for_run(api, run_id)
    assert api.post("/runs", json={"request": REQUEST}).json()["detail"]["code"] == "run_storage_full"
    assert api.post("/runs", content=iter([b"x" * 20_000, b"x" * 20_000])).status_code == 413
    store.records[run_id].expires = 0
    assert api.get(f"/runs/{run_id}").status_code == 404
    assert revise(api, run_id, 1).status_code == 404
    assert api.get(run["draft"]["document_url"]).status_code == 200
