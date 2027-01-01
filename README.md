# AI Document Generation Agent

An AI-powered document generation system that converts natural-language requests into structured Word documents using a LangGraph workflow with drafting, review, and bounded revision.

## Features

- **AI Planning:** *Generates a document plan with a title, sections, assumptions, and tasks.*
- **Workflow:** *Uses LangGraph to run fixed stages and Groq to generate plans, drafts, reviews, and revisions.*
- **Content Review:** *Reviews generated content and supports revisions when necessary.*
- **Word Generation:** *Creates downloadable `.docx` documents.*
- **Execution Tracking:** *Displays task statuses, execution logs, and document download links.*
- **Testing:** *Includes automated tests for API endpoints and agent workflows.*

## Architecture

The application follows this workflow:

FastAPI generates a document plan and runs it through LangGraph. The graph drafts the document, reviews that draft, and allows up to two revisions. Each revised draft is reviewed before export. A passing review produces a Word document. A failed review after the final revision returns `needs_attention` with no download URL.

## Tech Stack

- **Language:** Python
- **LLM:** Groq API
- **Agent Orchestration:** LangGraph
- **Backend:** FastAPI
- **Frontend:** Gradio
- **Document Generation:** Python-docx
- **Testing:** Pytest
- **Environment Management:** uv

## Prerequisites

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- A Groq API key

## Setup

1. Clone the repository and navigate to the project directory.

   ```bash
   https://github.com/Aparnamol-KS/Fluid-AI-Agent.git
   cd Fluid-AI-Agent
   ```

2. Install dependencies.

   ```bash
   uv sync
   ```

3. Create a `.env` file in the project root:

   ```env
   GROQ_API_KEY=your_groq_api_key
   ```

## Run the Application

Start the FastAPI backend:

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --workers 1 --no-access-log
```

In a separate terminal, start the Gradio interface:

```bash
uv run python -m app.ui
```

Open the local Gradio URL displayed in the terminal to submit document-generation requests.

## Run Tests

```bash
uv run pytest
```

The tests cover the API, Gradio callback, export storage, and agent workflow
using mocked Groq responses. Set `GROQ_API_KEY=offline-test-key` in your test
environment to run without a real key.

## Example Request

> Create a project proposal for a task management web application.

The agent plans the document, generates and reviews the content, and produces a downloadable Word document.

## Workflow response

`POST /agent` returns the validated `document_plan`, the executed `stages`, the
final status, and the latest draft's review outcome. Draft versions start at 1
and the revision counter starts at 0. Gradio uses the execution summary and
shows a download only when the workflow completes successfully.

## Local storage and operations

Run FastAPI and Gradio on loopback under your own OS account. Keep the project
and the Gradio cache in directories writable only by that account. Use
`GRADIO_TEMP_DIR` to select a private cache directory when needed. A download
URL grants access to any local process that can call the API and knows the URL.
Avoid publishing these ports through a proxy, tunnel, or Gradio share link.
Document prompts and drafts still go to Groq during generation.

New exports live under `outputs/managed-v2/<id>/`. Follow the returned
`document_url` as given. New URLs use opaque IDs and the response supplies a
title-based DOCX attachment name. Legacy DOCX files with generated filenames
remain in `outputs/` and their existing links still work. Cleanup only removes
expired managed exports. Expired IDs return HTTP 404 even before a sweep.
Gradio keeps its own temporary download copy and applies cache retention
independently. Completed exports are published with a same-directory atomic
rename. A process crash during a write can leave an unpublished temporary
file for manual cleanup.

Set these values in the environment or `.env` and restart the affected process.

| Setting | Default | Effect |
| --- | ---: | --- |
| `DRAFTFLOW_ARTIFACT_TTL_SECONDS` | 86400 | Managed export lifetime and Gradio cache retention |
| `DRAFTFLOW_CLEANUP_INTERVAL_SECONDS` | 300 | Interval between cleanup sweeps |
| `DRAFTFLOW_GENERATION_CAPACITY` | 2 | Maximum concurrent backend generation workers |
| `DRAFTFLOW_GENERATION_TIMEOUT_SECONDS` | 240 | Deadline for an admitted generation request |

An occupied backend returns HTTP 503 with
`detail.code=generation_capacity_exceeded`. The generation deadline returns
HTTP 504 with `detail.code=generation_deadline_exceeded`. A synchronous Groq
call, SDK retry, or filesystem operation can continue after the HTTP
deadline. Its worker keeps the slot until it exits. The concurrency bound
applies per backend process.

Responses include a server-generated `X-Correlation-ID`. Backend generation
logs use this ID with stage and event fields for tracing requests. The launch
command disables raw Uvicorn access logging.
