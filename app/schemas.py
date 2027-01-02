from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


PlanAction = Literal["draft_content", "review_content", "create_document"]
Stage = Literal["draft_content", "review_content", "revise_content", "create_document"]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class PlannedTask(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)

    id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
    description: Description
    action: PlanAction


class DocumentPlan(BaseModel):
    title: ShortText
    document_type: ShortText
    assumptions: list[Description] = Field(default_factory=list, max_length=12)
    sections: list[ShortText] = Field(min_length=2, max_length=12)
    tasks: list[PlannedTask] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def validate_tasks(self):
        if [task.action for task in self.tasks] != [
            "draft_content",
            "review_content",
            "create_document",
        ]:
            raise ValueError("Tasks must draft, review, and create the document in order.")
        if len({task.id for task in self.tasks}) != len(self.tasks):
            raise ValueError("Task IDs must be unique.")
        return self


class AgentRequest(BaseModel):
    request: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=5000)]


class ReviewVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    passed: bool
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]

    @model_validator(mode="after")
    def require_actionable_feedback(self):
        if not self.passed and not self.feedback:
            raise ValueError("A failed review requires feedback.")
        return self


class ReviewStatus(BaseModel):
    draft_version: int = Field(ge=1)
    outcome: Literal["passed", "failed"]


class StageResult(BaseModel):
    stage: Stage
    revision_number: int = Field(ge=0)
    draft_version: int = Field(ge=1)
    review_outcome: Literal["passed", "failed"] | None = None


class Task(BaseModel):
    id: str
    description: str
    action: Stage
    status: Literal["pending", "completed"] = "pending"


class WorkflowResult(BaseModel):
    status: Literal["completed", "needs_attention"]
    stage: Stage
    revision_number: int = Field(ge=0)
    draft_version: int = Field(ge=1)
    review: ReviewStatus
    stages: list[StageResult]
    document_path: str | None = None
    content: str
    feedback: str


class AgentResponse(BaseModel):
    message: str
    title: str
    plan: list[Task]
    assumptions: list[str]
    execution_log: list[str]
    document_url: str | None
    document_plan: DocumentPlan
    status: Literal["completed", "needs_attention"]
    stage: Stage
    revision_number: int
    draft_version: int
    review: ReviewStatus
    stages: list[StageResult]


class RevisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instructions: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=2000)]
    expected_version: int = Field(strict=True, ge=1)


class RunReview(ReviewStatus):
    feedback: str


class DraftPreview(BaseModel):
    title: str
    document_type: str
    assumptions: list[str]
    markdown: str
    draft_version: int
    revision_count: int
    automatic_revisions: int
    review: RunReview
    document_url: str | None


RunStage = Literal["planning", "revise_requested", "draft_content", "review_content", "revise_content", "create_document"]


class RunStep(BaseModel):
    stage: RunStage
    status: Literal["running", "completed", "failed"]
    description: str | None = None
    draft_version: int | None = None
    automatic_revision: int | None = None
    review: RunReview | None = None


class RunError(BaseModel):
    status_code: int
    code: str
    message: str


class RunSnapshot(BaseModel):
    id: str
    correlation_id: str
    status: Literal["running", "completed", "needs_attention", "failed", "timeout"]
    operation: Literal["generation", "revision"]
    stages: list[RunStep]
    draft: DraftPreview | None = None
    error: RunError | None = None
