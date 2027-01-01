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
uv run uvicorn app.main:app --reload
```

In a separate terminal, start the Gradio interface:

```bash
uv run python app/ui.py
```

Open the local Gradio URL displayed in the terminal to submit document-generation requests.

## Run Tests

```bash
uv run pytest
```

The tests cover the API and agent workflow, including content revision scenarios using mocked responses.

## Example Request

> Create a project proposal for a task management web application.

The agent plans the document, generates and reviews the content, and produces a downloadable Word document.

## Workflow response

`POST /agent` returns the validated `document_plan`, the executed `stages`, the
final status, and the latest draft's review outcome. Draft versions start at 1
and the revision counter starts at 0. Gradio uses the execution summary and
shows a download only when the workflow completes successfully.
