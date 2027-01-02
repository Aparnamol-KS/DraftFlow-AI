import os

import pytest

os.environ["GROQ_API_KEY"] = "offline-test-key"


@pytest.fixture(autouse=True)
def block_unmocked_provider(monkeypatch):
    from app.llm_client import client

    def blocked(**_):
        pytest.fail("A test reached the Groq client without a mocked provider.")

    monkeypatch.setattr(client.chat.completions, "create", blocked)
