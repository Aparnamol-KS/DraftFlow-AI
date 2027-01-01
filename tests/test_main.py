import pytest

from app.llm_client import LLMProviderError
from app.main import handle_provider_error


@pytest.mark.parametrize(
    ("error_type", "status_code", "expected_status"),
    [
        ("timeout", None, 504),
        ("connection", None, 502),
        ("http", 429, 503),
        ("http", 408, 504),
        ("http", 409, 503),
        ("http", 500, 502),
        ("http", 401, 502),
        ("http", 403, 502),
    ],
)
def test_handle_provider_error(
    error_type,
    status_code,
    expected_status,
):
    error = LLMProviderError(
        "Test provider error",
        retryable=True,
        error_type=error_type,
        status_code=status_code,
    )

    response = handle_provider_error(error)

    assert response.status_code == expected_status
