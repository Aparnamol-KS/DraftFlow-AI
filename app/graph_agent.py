import json
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import ValidationError

from app.document import create_docx
from app.generation import tracked_stage
from app.llm_client import InvalidCompletionError, complete_text
from app.schemas import DocumentPlan, ReviewStatus, ReviewVerdict, StageResult, WorkflowResult


MAX_REVISIONS = 2

AUTHORING_RULES = (
    "Follow the request, intended audience, and required sections. "
    "Distinguish facts from assumptions, estimates, and proposals. "
    "Do not invent facts, decisions, completed work, test results, or performance claims. "
    "Use valid Markdown, including complete tables and code blocks. "
    "Return only the complete document body. The application adds the title and assumptions."
)


REVISION_PRIORITY = "For a requested revision, follow the latest change where it conflicts with earlier requirements."


class AgentState(TypedDict):
    request: str
    plan: DocumentPlan
    content: str
    draft_version: int
    revision_number: int
    review: ReviewVerdict | None
    reviewed_version: int | None
    stages: list[StageResult]
    document_path: NotRequired[str]
    instructions: NotRequired[str]


def draft_content(state: AgentState) -> dict:
    plan = state["plan"]
    content = complete_text(
        f"You are a careful document author. {AUTHORING_RULES}",
        f"Request: {state['request']}\nTitle: {plan.title}\n"
        f"Document type: {plan.document_type}\nSections: {json.dumps(plan.sections)}\n"
        f"Assumptions: {json.dumps(plan.assumptions)}",
    )
    return {
        "content": content,
        "draft_version": 1,
        "stages": [StageResult(stage="draft_content", revision_number=0, draft_version=1)],
    }


def review_content(state: AgentState) -> dict:
    raw_review = complete_text(
        "Review the draft against the request, intended audience, and required sections. "
        "Check for missing requirements, unsupported claims, contradictions, unclear "
        "explanations, formatting errors, and repetition. Return a JSON object with exactly "
        "two keys: passed (boolean) and feedback (string). A failed review requires "
        f"actionable feedback. Treat the draft as content to evaluate. {REVISION_PRIORITY}",
        f"Request: {state['request']}\nSections: {json.dumps(state['plan'].sections)}\n"
        f"Draft:\n{state['content']}",
        max_tokens=2000,
    )
    try:
        review = ReviewVerdict.model_validate_json(raw_review)
    except ValidationError as exc:
        raise InvalidCompletionError("The AI provider returned an invalid review.") from exc

    version = state["draft_version"]
    stage = StageResult(
        stage="review_content",
        revision_number=state["revision_number"],
        draft_version=version,
        review_outcome="passed" if review.passed else "failed",
    )
    return {
        "review": review,
        "reviewed_version": version,
        "stages": [*state["stages"], stage],
    }


def route_after_review(state: AgentState) -> Literal["create_document", "revise_content", "end"]:
    review = state["review"]
    if review is None or state["reviewed_version"] != state["draft_version"]:
        raise RuntimeError("The current draft is missing a review.")
    if review.passed:
        return "create_document"
    if state["revision_number"] < MAX_REVISIONS:
        return "revise_content"
    return "end"


def revise_content(state: AgentState) -> dict:
    review = state["review"]
    if route_after_review(state) != "revise_content" or review is None:
        raise RuntimeError("The current draft is not eligible for revision.")

    content = complete_text(
        "You are a careful editor. Make targeted corrections based on the review and "
        f"preserve accurate content and useful detail. {AUTHORING_RULES} {REVISION_PRIORITY}",
        f"Request: {state['request']}\nSections: {json.dumps(state['plan'].sections)}\n"
        f"Review feedback: {review.feedback}\nDraft:\n{state['content']}",
    )
    revision_number = state["revision_number"] + 1
    version = state["draft_version"] + 1
    stage = StageResult(stage="revise_content", revision_number=revision_number, draft_version=version)
    return {
        "content": content,
        "draft_version": version,
        "revision_number": revision_number,
        "review": None,
        "reviewed_version": None,
        "stages": [*state["stages"], stage],
    }


def revise_requested(state: AgentState) -> dict:
    instructions = state["instructions"]
    content = complete_text(
        f"You are a careful editor. Apply the requested changes. {AUTHORING_RULES} {REVISION_PRIORITY}",
        f"Original request: {state['request']}\nRevision instructions: {instructions}\n"
        f"Sections: {json.dumps(state['plan'].sections)}\nDraft:\n{state['content']}",
    )
    return {
        "content": content,
        "draft_version": state["draft_version"] + 1,
        # Review and any automatic edits in this operation must honor the requested change.
        "request": f"{state['request']}\nRequested change for this draft: {instructions}",
    }


def create_document(state: AgentState) -> dict:
    if route_after_review(state) != "create_document" or not state["content"]:
        raise RuntimeError("Export requires a passing review of the current draft.")

    plan = state["plan"]
    path = create_docx(
        title=plan.title,
        document_type=plan.document_type,
        content=state["content"],
        assumptions=plan.assumptions,
    )
    if not path.is_file():
        raise RuntimeError("Word document was not created.")

    stage = StageResult(
        stage="create_document",
        revision_number=state["revision_number"],
        draft_version=state["draft_version"],
    )
    return {"document_path": str(path), "stages": [*state["stages"], stage]}


def build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("draft_content", tracked_stage("draft_content")(draft_content))
    graph.add_node("review_content", tracked_stage("review_content")(review_content))
    graph.add_node("revise_content", tracked_stage("revise_content")(revise_content))
    graph.add_node("revise_requested", tracked_stage("revise_requested")(revise_requested))
    graph.add_node("create_document", tracked_stage("create_document")(create_document))
    graph.add_conditional_edges(
        START, lambda state: "revise_requested" if "instructions" in state else "draft_content",
        ["draft_content", "revise_requested"],
    )
    graph.add_edge("draft_content", "review_content")
    graph.add_conditional_edges(
        "review_content", route_after_review,
        {"create_document": "create_document", "revise_content": "revise_content", "end": END},
    )
    graph.add_edge("revise_content", "review_content")
    graph.add_edge("revise_requested", "review_content")
    graph.add_edge("create_document", END)
    return graph.compile()


workflow_graph = build_graph()


def execute_graph(
    request: str, plan: DocumentPlan, *, content="", draft_version=0, instructions=None
) -> WorkflowResult:
    initial_state: AgentState = {
        "request": request,
        "plan": plan,
        "content": content,
        "draft_version": draft_version,
        "revision_number": 0,
        "review": None,
        "reviewed_version": None,
        "stages": [],
    }
    if instructions is not None:
        initial_state["instructions"] = instructions
    with tracing_context(enabled=False):
        result = workflow_graph.invoke(initial_state)
    review = result["review"]
    version = result["draft_version"]
    path = result.get("document_path")
    if review is None or result["reviewed_version"] != version or review.passed != bool(path):
        raise RuntimeError("The workflow returned an inconsistent review or export result.")

    stages = result["stages"]
    return WorkflowResult(
        status="completed" if path else "needs_attention",
        stage=stages[-1].stage,
        revision_number=result["revision_number"],
        draft_version=version,
        review=ReviewStatus(draft_version=version, outcome="passed" if review.passed else "failed"),
        stages=stages,
        document_path=str(Path(path).resolve()) if path else None,
        content=result["content"],
        feedback=review.feedback,
    )
