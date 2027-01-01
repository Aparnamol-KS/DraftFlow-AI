import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from app.agent import generate_plan
from app.graph_agent import execute_graph
from app.llm_client import LLMProviderError
from app.schemas import AgentRequest, AgentResponse, Task

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Fluid AI Autonomous Agent",
    description=(
        "An LLM-powered agent that plans tasks, executes them, "
        "and generates business documents."
    ),
    version="1.0.0",
)

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "outputs"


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
                {"loc": error["loc"], "type": error["type"], "msg": "Invalid request value."}
                for error in exc.errors()
            ]
        },
    )


@app.get("/health")
def health_check():
    return {"status": "healthy"}


@app.post("/agent", response_model=AgentResponse)
async def run_agent(payload: AgentRequest):
    try:
        plan = await run_in_threadpool(generate_plan, payload.request)
        result = await run_in_threadpool(execute_graph, payload.request, plan)
        filename = Path(result.document_path).name if result.document_path else None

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
            document_url=f"/documents/{filename}" if filename else None,
            document_plan=plan,
            status=result.status,
            stage=result.stage,
            revision_number=result.revision_number,
            draft_version=result.draft_version,
            review=result.review,
            stages=result.stages,
        )
    except LLMProviderError as exc:
        logger.warning(
            "Provider failure: type=%s status=%s retryable=%s",
            exc.error_type, exc.status_code, exc.retryable,
        )
        raise handle_provider_error(exc) from None
    except Exception:
        logger.error("Document workflow failed internally")
        raise HTTPException(status_code=500, detail="Document generation failed internally.") from None


@app.get("/documents/{filename}")
def download_document(filename: str):
    # Only serve DOCX files from the designated output directory.
    if Path(filename).name != filename or not filename.endswith(".docx"):
        raise HTTPException(
            status_code=400,
            detail="Invalid filename.",
        )

    file_path = (OUTPUT_DIR / filename).resolve()

    if file_path.parent != OUTPUT_DIR.resolve() or not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    return FileResponse(
        path=file_path,
        media_type=(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ),
        filename=filename,
    )
