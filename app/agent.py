from pydantic import ValidationError

from app.llm_client import InvalidCompletionError, complete_text
from app.schemas import DocumentPlan


def generate_plan(user_request: str) -> DocumentPlan:
    """Generate and validate a plan, retrying once if validation fails."""

    system_prompt = """
You are a planning agent that creates execution plans for business documents.

Return exactly one valid JSON object without Markdown fences or explanations.

The object must contain all five keys:
- title: string
- document_type: string
- assumptions: array of strings
- sections: array of 2 to 12 strings
- tasks: array containing exactly three task objects

Each task must contain:
- id: string
- description: string
- action: string

Include these actions exactly once and in this order:
1. draft_content
2. review_content
3. create_document

Adapt the title, assumptions, section headings, and task descriptions
to the user's request. Do not present unknown information as confirmed facts.
Return every required field, even when assumptions is an empty array.
"""

    user_prompt = f"""
Create an execution plan for this request:

{user_request}

Return JSON following this structure, adapted to the request:

{{
  "title": "Document title",
  "document_type": "Project Plan",
  "assumptions": [],
  "sections": [
    "Executive Summary",
    "Recommendations"
  ],
  "tasks": [
    {{
      "id": "T1",
      "description": "Draft the requested document",
      "action": "draft_content"
    }},
    {{
      "id": "T2",
      "description": "Review the draft",
      "action": "review_content"
    }},
    {{
      "id": "T3",
      "description": "Generate the Word document",
      "action": "create_document"
    }}
  ]
}}
"""

    last_error = None
    previous_raw = None

    for attempt in range(2):
        prompt = user_prompt

        if attempt == 1:
            prompt += f"""

Your previous response failed Pydantic validation.

Validation error:
{last_error}

Previous response:
{previous_raw}

Correct the response. Include all five required keys:
title, document_type, assumptions, sections, and tasks.

Include exactly three tasks with these actions in this order:
draft_content, review_content, create_document.

Return only a complete, valid JSON object.
"""

        raw = complete_text(system_prompt, prompt, max_tokens=6000)
        previous_raw = raw

        try:
            return DocumentPlan.model_validate_json(raw)
        except ValidationError as exc:
            last_error = exc.errors(include_input=False, include_context=False, include_url=False)

    raise InvalidCompletionError("The AI provider returned an invalid document plan.", category="plan_schema")
