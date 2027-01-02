import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders

from app.agent import generate_plan
from app.document import OUTPUT_DIR
from app.export_storage import cleanup_expired, lease_export
from app.generation import (
    GenerationCapacityError, GenerationDeadlineError, GenerationRunner,
    correlation_id, log_event, tracked_stage,
)
from app.graph_agent import execute_graph
from app.llm_client import LLMProviderError
from app.runs import RunStore
from app.schemas import AgentRequest, AgentResponse, RevisionRequest, RunSnapshot, Task
from app.settings import (
    ARTIFACT_TTL, CLEANUP_INTERVAL, GENERATION_CAPACITY, GENERATION_TIMEOUT, RUN_CAPACITY, RUN_TTL,
)

runner = GenerationRunner(GENERATION_CAPACITY, GENERATION_TIMEOUT)
runs = RunStore(RUN_CAPACITY, RUN_TTL)


@asynccontextmanager
async def lifespan(_app):
    await run_in_threadpool(cleanup_expired, OUTPUT_DIR, ARTIFACT_TTL)

    async def sweep():
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL)
            runs.sweep()
            await run_in_threadpool(cleanup_expired, OUTPUT_DIR, ARTIFACT_TTL)

    task = asyncio.create_task(sweep())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    lifespan=lifespan,
    title="DraftFlow AI",
    description=(
        "An LLM-powered agent that plans tasks, executes them, "
        "and generates business documents."
    ),
    version="1.0.0",
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


class CorrelationMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        token = correlation_id.set(request_id)

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Correlation-ID"] = request_id
                if scope["path"] == "/runs" or scope["path"].startswith("/runs/"):
                    MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            correlation_id.reset(token)


class RequestSizeMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > 32 * 1024:
                response = JSONResponse({"detail": "Request body exceeds 32 KiB."}, status_code=413)
                await response(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body"):
                break

        async def replay():
            nonlocal body
            if body is None:
                return await receive()
            message = {"type": "http.request", "body": bytes(body), "more_body": False}
            body = None
            return message

        await self.app(scope, replay, send)


app.add_middleware(RequestSizeMiddleware)
app.add_middleware(CorrelationMiddleware)


def handle_provider_error(exc: LLMProviderError) -> HTTPException:
    """Convert provider failures into appropriate API responses."""

    if exc.error_type == "timeout":
        status_code = 504
        detail = "The AI provider took too long to respond."

    elif exc.error_type == "connection":
        status_code = 502
        detail = "Could not connect to the AI provider."

    elif exc.status_code == 429:
        status_code = 503
        detail = "The AI provider is currently rate-limiting requests."

    elif exc.status_code == 408:
        status_code = 504
        detail = "The AI provider request timed out."

    elif exc.status_code == 409:
        status_code = 503
        detail = "The AI provider could not process the request temporarily."

    elif exc.error_type == "invalid_response":
        status_code = 502
        detail = "The AI provider returned an unusable response."

    else:
        status_code = 502
        detail = "The AI provider failed to process the request."

    return HTTPException(
        status_code=status_code,
        detail=detail,
    )


@app.exception_handler(RequestValidationError)
async def handle_invalid_request(_request: Request, exc: RequestValidationError):
    # FastAPI's default validation errors include the submitted input.
    return JSONResponse(
        status_code=422,
        content={
            "detail": [
                {
                    "loc": error["loc"][:1] if error["type"] == "extra_forbidden" else error["loc"],
                    "type": error["type"],
                    "msg": "Invalid request value.",
                }
                for error in exc.errors()
            ]
        },
    )


@app.get("/health")
def health_check():
    return {"status": "healthy"}


@tracked_stage("planning")
def plan_document(request: str):
    return generate_plan(request)


def generate_response(request: str):
    plan = plan_document(request)
    result = execute_graph(request, plan)
    export_id = Path(result.document_path).parent.name if result.document_path else None

    descriptions = {task.action: task.description for task in plan.tasks}
    actions = dict.fromkeys(event.stage for event in result.stages)
    tasks = [
        Task(
            id=f"T{index}",
            description=descriptions.get(action, "Revise Content"),
            action=action,
            status="completed",
        )
        for index, action in enumerate(actions, start=1)
    ]
    log = ["LangGraph execution started."]
    for event in result.stages:
        if event.stage == "draft_content":
            log.append("Draft content generated.")
        elif event.stage == "review_content":
            log.append(f"Review {event.review_outcome} for draft {event.draft_version}.")
        elif event.stage == "revise_content":
            log.append(f"Draft revised (revision {event.revision_number}).")
        else:
            log.append("Word document generated.")

    if result.status == "needs_attention":
        message = "The final draft needs attention. The review did not pass after the allowed revisions."
    else:
        message = "The agent completed the workflow and generated a Word document."

    return AgentResponse(
        message=message,
        title=plan.title,
        plan=tasks,
        assumptions=plan.assumptions,
        execution_log=log,
        document_url=f"/documents/{export_id}" if export_id else None,
        document_plan=plan,
        status=result.status,
        stage=result.stage,
        revision_number=result.revision_number,
        draft_version=result.draft_version,
        review=result.review,
        stages=result.stages,
    )


@app.post("/agent", response_model=AgentResponse)
async def run_agent(payload: AgentRequest):
    log_event("requested")
    try:
        result = await runner.run(lambda: generate_response(payload.request))
        log_event(result.status)
        return result
    except Exception as exc:
        raise describe_generation_error(exc) from None


def describe_generation_error(exc: Exception) -> HTTPException:
    if isinstance(exc, GenerationCapacityError):
        log_event("capacity_exceeded", level=logging.WARNING)
        return HTTPException(
            status_code=503,
            detail={"code": "generation_capacity_exceeded", "message": "All generation slots are busy."},
        )
    if isinstance(exc, GenerationDeadlineError):
        log_event("deadline_exceeded", level=logging.WARNING)
        return HTTPException(
            status_code=504,
            detail={"code": "generation_deadline_exceeded", "message": "Document generation exceeded its time limit."},
        )
    if isinstance(exc, LLMProviderError):
        log_event("provider_failure", level=logging.WARNING)
        return handle_provider_error(exc)
    log_event("internal_failure", level=logging.ERROR)
    return HTTPException(status_code=500, detail="Document generation failed internally.")


@app.post("/runs", response_model=RunSnapshot, status_code=202)
async def create_run(payload: AgentRequest):
    return runs.start(runs.create(payload.request), runner, plan_document, describe_generation_error)


@app.get("/runs/{run_id}", response_model=RunSnapshot)
async def get_run(run_id: str):
    return runs.get(run_id).read()


@app.post("/runs/{run_id}/revisions", response_model=RunSnapshot, status_code=202)
async def revise_run(run_id: str, payload: RevisionRequest):
    run = runs.get(run_id)
    if run.snapshot.status == "running":
        raise HTTPException(409, "This run already has an operation in progress.")
    draft = run.snapshot.draft
    if draft is None:
        raise HTTPException(409, "This run has no draft to revise.")
    if draft.draft_version != payload.expected_version:
        raise HTTPException(409, {
            "code": "stale_draft_version",
            "message": "A newer draft is available. Review it before submitting your changes again.",
        })
    return runs.start(
        run, runner, plan_document, describe_generation_error, instructions=payload.instructions,
    )


class DownloadResponse(FileResponse):
    def __init__(self, path, info, release):
        super().__init__(
            path,
            stat_result=info,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=path.name,
            headers={"Cache-Control": "no-store"},
        )
        self.release = release

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        except* OSError:
            # FileResponse has started the transfer. Let the server close it
            # without exposing the filesystem exception or a truncated success.
            log_event("storage_failure", stage="download", level=logging.ERROR)
        finally:
            self.release()


@app.get("/documents/{document_key}")
def download_document(document_key: str):
    try:
        path, info, release = lease_export(OUTPUT_DIR, document_key, ARTIFACT_TTL)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid document ID.") from None
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Document not found.") from None
    except OSError:
        log_event("storage_failure", stage="download", level=logging.ERROR)
        raise HTTPException(status_code=500, detail="Document could not be opened.") from None

    return DownloadResponse(path, info, release)


frontend_dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if (frontend_dist / "index.html").is_file():
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="workspace")
