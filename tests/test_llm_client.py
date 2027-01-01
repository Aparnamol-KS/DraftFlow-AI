from app import llm_client
import pytest

def test_create_chat_completion_forwards_arguments(monkeypatch):
    captured = {}

    def fake_create(**kwargs):
        captured.update(kwargs)
        return "mock-response"

    monkeypatch.setattr(
        llm_client.client.chat.completions,
        "create",
        fake_create,
    )

    result = llm_client.create_chat_completion(
        model="test-model",
        messages=[{"role": "user", "content": "Hello"}],
        temperature=0.2,
    )

    assert result == "mock-response"
    assert captured == {
        "model": "test-model",
        "messages": [{"role": "user", "content": "Hello"}],
        "temperature": 0.2,
    }




def test_timeout_error_is_normalized(monkeypatch):
    class FakeTimeoutError(Exception):
        pass

    def fake_create(**kwargs):
        raise FakeTimeoutError("Request timed out")

    monkeypatch.setattr(
        llm_client,
        "APITimeoutError",
        FakeTimeoutError,
    )
    monkeypatch.setattr(
        llm_client.client.chat.completions,
        "create",
        fake_create,
    )

    with pytest.raises(llm_client.LLMProviderError) as exc_info:
        llm_client.create_chat_completion(model="test-model")

    error = exc_info.value

    assert error.error_type == "timeout"
    assert error.retryable is True
    assert error.status_code is None
    assert isinstance(error.__cause__, FakeTimeoutError)


def test_connection_error_is_normalized(monkeypatch):
    class FakeConnectionError(Exception):
        pass

    def fake_create(**kwargs):
        raise FakeConnectionError("Connection failed")

    monkeypatch.setattr(
        llm_client,
        "APIConnectionError",
        FakeConnectionError,
    )
    monkeypatch.setattr(
        llm_client.client.chat.completions,
        "create",
        fake_create,
    )

    with pytest.raises(llm_client.LLMProviderError) as exc_info:
        llm_client.create_chat_completion(model="test-model")

    error = exc_info.value

    assert error.error_type == "connection"
    assert error.retryable is True
    assert isinstance(error.__cause__, FakeConnectionError)


@pytest.mark.parametrize(
    "status_code, expected_retryable",
    [
        (408, True),
        (409, True),
        (429, True),
        (500, True),
        (502, True),
        (503, True),
        (400, False),
        (401, False),
        (403, False),
        (404, False),
    ],
)
def test_http_error_classification(
    monkeypatch,
    status_code,
    expected_retryable,
):
    class FakeAPIStatusError(Exception):
        def __init__(self, status_code, request_id=None):
            super().__init__(f"HTTP {status_code}")
            self.status_code = status_code
            self.request_id = request_id

    def fake_create(**kwargs):
        raise FakeAPIStatusError(
            status_code,
            request_id="req_test_123",
        )

    monkeypatch.setattr(
        llm_client,
        "APIStatusError",
        FakeAPIStatusError,
    )
    monkeypatch.setattr(
        llm_client.client.chat.completions,
        "create",
        fake_create,
    )

    with pytest.raises(llm_client.LLMProviderError) as exc_info:
        llm_client.create_chat_completion(model="test-model")

    error = exc_info.value

    assert error.error_type == "http"
    assert error.status_code == status_code
    assert error.retryable is expected_retryable
    assert error.request_id == "req_test_123"
