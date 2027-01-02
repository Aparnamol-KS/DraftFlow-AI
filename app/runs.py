"""Bounded, process-local document workspace state."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException

from app.document import strip_duplicate_title
from app.generation import correlation_id, log_event, stage_observer
from app.graph_agent import execute_graph
from app.schemas import DocumentPlan, DraftPreview, RunError, RunReview, RunSnapshot, RunStep


@dataclass
class Run:
    request: str
    id: str = field(default_factory=lambda: uuid4().hex)
    plan: DocumentPlan | None = None
    expires: float = 0
    snapshot: RunSnapshot = field(init=False)
    lock: Lock = field(default_factory=Lock)

    def read(self):
        with self.lock:
            return self.snapshot.model_copy(update={"stages": list(self.snapshot.stages)})


class RunStore:
    def __init__(self, capacity: int, ttl: int):
        self.capacity = capacity
        self.ttl = ttl
        self.records: dict[str, Run] = {}
        self.tasks: set[asyncio.Task] = set()

    def sweep(self):
        now = monotonic()
        for key in list(self.records):
            run = self.records[key]
            if run.snapshot.status != "running" and run.expires <= now:
                del self.records[key]

    def get(self, key: str) -> Run:
        self.sweep()
        run = self.records.get(key)
        if run is None:
            raise HTTPException(404, "This run expired or could not be found.")
        return run

    def create(self, request: str) -> Run:
        self.sweep()
        if len(self.records) >= self.capacity:
            raise HTTPException(503, {
                "code": "run_storage_full",
                "message": "The local workspace is full. Try again after an older run expires.",
            })
        return Run(request)

    def start(self, run, runner, planner, describe_error, *, instructions=None):
        log_event("requested")
        previous = getattr(run, "snapshot", None)
        draft = previous.draft if previous else None
        snapshot = RunSnapshot(
            id=run.id,
            correlation_id=correlation_id.get(),
            status="running",
            operation="revision" if instructions is not None else "generation",
            stages=[],
            draft=draft,
        )
        steps = snapshot.stages
        lock = run.lock
        closed = False
        active_version = draft.draft_version if draft else None
        automatic_revision = 0
        next_version = (active_version or 0) + 1
        descriptions = {task.action: task.description for task in run.plan.tasks} if run.plan else {}

        def observe(stage, status, result):
            nonlocal active_version, automatic_revision, next_version
            with lock:
                if closed:
                    return
                if status == "running":
                    version = active_version
                    if stage in ("draft_content", "revise_requested", "revise_content"):
                        version = next_version
                    attempt = automatic_revision + 1 if stage == "revise_content" else None
                    steps.append(RunStep(
                        stage=stage, status=status, draft_version=version, automatic_revision=attempt,
                        description=descriptions.get(stage),
                    ))
                    return
                step = steps[-1]
                review = None
                if status == "completed" and isinstance(result, dict):
                    if "draft_version" in result:
                        active_version = result["draft_version"]
                        next_version = active_version + 1
                    automatic_revision = result.get("revision_number", automatic_revision)
                    if result.get("review") is not None:
                        verdict = result["review"]
                        review = RunReview(
                            draft_version=result["reviewed_version"],
                            outcome="passed" if verdict.passed else "failed",
                            feedback=verdict.feedback,
                        )
                steps[-1] = step.model_copy(update={"status": status, "review": review})

        def work():
            token = stage_observer.set(observe)
            try:
                if draft is None:
                    plan = planner(run.request)
                    descriptions.update((task.action, task.description) for task in plan.tasks)
                    return plan, execute_graph(run.request, plan)
                return run.plan, execute_graph(
                    run.request, run.plan, content=draft.markdown,
                    draft_version=draft.draft_version, instructions=instructions,
                )
            finally:
                stage_observer.reset(token)

        try:
            pending = runner.start(work)
        except Exception as exc:
            raise describe_error(exc) from None

        async def finish():
            nonlocal closed
            updates = {}
            try:
                plan, result = await pending
                export = Path(result.document_path).parent.name if result.document_path else None
                preview = DraftPreview(
                    title=plan.title,
                    document_type=plan.document_type,
                    assumptions=plan.assumptions,
                    markdown=strip_duplicate_title(result.content, plan.title),
                    draft_version=result.draft_version,
                    revision_count=result.draft_version - 1,
                    automatic_revisions=result.revision_number,
                    review=RunReview(**result.review.model_dump(), feedback=result.feedback),
                    document_url=f"/documents/{export}" if export else None,
                )
                if draft and draft.review.outcome == "passed" and result.status == "needs_attention":
                    preview = draft
                run.plan = plan
                updates = {"status": result.status, "draft": preview}
                log_event(result.status)
            except Exception as exc:
                error = describe_error(exc)
                detail = error.detail if isinstance(error.detail, dict) else {"message": error.detail}
                updates = {
                    "status": "timeout" if error.status_code == 504 else "failed",
                    "error": RunError(
                        status_code=error.status_code,
                        code=detail.get("code", "generation_failed"),
                        message=detail["message"],
                    ),
                }
            finally:
                with lock:
                    closed = True
                    if steps and steps[-1].status == "running":
                        steps[-1] = steps[-1].model_copy(update={"status": "failed"})
                    updates["stages"] = list(steps)
                run.expires = monotonic() + self.ttl
                run.snapshot = snapshot.model_copy(update=updates)

        run.snapshot = snapshot
        self.records[run.id] = run
        task = asyncio.create_task(finish())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return run.read()

