"""Local Uvicorn app used only by the Playwright integration tests."""

import json
from tempfile import TemporaryDirectory
from pathlib import Path
from time import sleep

from app import document, llm_client, main
from app.llm_client import LLMProviderError
from test_graph_agent import APPROVED, PLAN, REJECTED, completion

outputs = TemporaryDirectory(prefix="draftflow-test-")
document.OUTPUT_DIR = main.OUTPUT_DIR = Path(outputs.name)

DRAFT = """# **Onboarding Guide**

## First week

Read the handbook and meet your team.

| Day | Activity |
| --- | --- |
| Monday | Orientation |

```text
Onboarding checklist
```
"""

UNSAFE_MARKDOWN = """
<script>alert('unsafe')</script>

<img src="x" onerror="alert(1)">

[Unsafe link](javascript:alert%281%29)
"""


def fake_completion(**kwargs):
    messages = kwargs["messages"]
    system, request = (message["content"] for message in messages)
    sleep(0.45)
    if "Test a failed revision" in request:
        raise LLMProviderError("Mock provider failure", retryable=True, error_type="timeout")
    if kwargs["max_completion_tokens"] == 2000:
        return completion(REJECTED if "always needs changes" in request and "Requested change" not in request else APPROVED)
    if "careful editor" in system:
        return completion("## First week\n\nRevised onboarding checklist.")
    if "careful document author" in system:
        return completion(DRAFT + UNSAFE_MARKDOWN if "Markdown security example" in request else DRAFT)
    return completion(json.dumps(PLAN))


llm_client.client.chat.completions.create = fake_completion
app = main.app
