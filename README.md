# DraftFlow AI

DraftFlow AI turns a prompt into a reviewed document with a Markdown preview and a Word download. The React workspace shows live workflow stages, review feedback by draft version, and the results of user-requested revisions.

![Desktop workspace with a horizontal Plan, Draft, Review, and Export workflow above the prompt and draft preview](docs/screenshots/workspace-desktop.png)

[View the mobile workspace](docs/screenshots/workspace-mobile.png) to see the two-column workflow and stacked panels. Both screenshots show the running app with a mocked provider response.

## Features

- Live planning, drafting, review, revision, and export progress.
- Versioned review feedback, up to two automatic revisions per cycle, and user-requested revisions with stale-version protection.
- Sanitized Markdown preview and Word export after a passing review.
- Responsive dark workspace with keyboard-operable forms, accessible status messages, and readable Inter typography.

## Setup and startup

Install [uv](https://docs.astral.sh/uv/) and use Node.js 24 LTS with npm. From the repository root:

```bash
uv sync --locked
npm --prefix frontend ci
```

Create a project-root `.env` containing `GROQ_API_KEY=your_groq_api_key`. Keep the key on the backend. Vite variables and the frontend build must never contain it.

Start FastAPI from the repository root:

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --workers 1 --no-access-log
```

In a separate terminal, start Vite:

```bash
npm --prefix frontend run dev
```

Open the local Vite URL shown in the terminal, usually http://localhost:5173. Vite proxies `/runs`, `/documents`, `/agent`, and `/health` to `http://127.0.0.1:8000`. Set `DRAFTFLOW_PROXY_TARGET` in Vite's process environment to use a different backend address.

To serve the production build locally, run `npm --prefix frontend run build` and then start or restart FastAPI with the command above. Open http://127.0.0.1:8000. FastAPI mounts `frontend/dist` at startup when a build exists. The browser uses same-origin URLs for API calls and downloads.

## Create a document

1. Enter a prompt with the purpose, audience and required sections. Select **Generate document**.
2. Follow **Workflow** through **Plan**, **Draft**, **Review**, and **Export**. Open **Execution history** to see individual events, including up to two automatic revisions per cycle. A passing review enables **Download Word document**.
3. Use **Review feedback** to inspect the verdict for the displayed version. A run that reaches the automatic revision limit with a failing review shows **Needs attention**.
4. Enter your changes under **Revision instructions** and select **Request revision**. DraftFlow reuses the plan, edits the submitted version, and reviews the result. The previous draft and its download stay available while the revision runs and if the operation fails. If the new draft exhausts its automatic revisions, **Review feedback** shows its verdict while the preview retains the last approved draft when one exists.
5. Select **Download Word document**. The downloaded file uses the attachment filename supplied by the backend.

## Architecture and appearance

FastAPI validates requests, admits generation and revision jobs to a shared worker pool, and enforces operation deadlines. The React workspace polls FastAPI for run snapshots that carry stage events and draft state. Groq supplies planning, drafting, editing, and review responses. After planning, LangGraph runs the drafting and review cycle. Requested revisions reuse the existing plan and enter the same graph at the edit step. Review feedback is versioned, and DOCX export requires a passing review for the exact version being exported.

```mermaid
flowchart TD
    Prompt["React workspace or API client"] --> Plan["FastAPI plans the document with Groq"]
    Plan --> Draft["LangGraph drafts with Groq"]
    Revision["User submits changes and expected version"] --> Edit["LangGraph revises the draft"]
    Edit --> Review{"Review current draft version"}
    Draft --> Review
    Review -->|Pass| Export["Create and publish Word document"]
    Review -->|Fail, attempts remain| Auto["Automatic revision"]
    Auto --> Review
    Review -->|Fail, attempts exhausted| Attention["Show needs attention and feedback"]
```

The React app uses a typed API client in `frontend/src/api`, run contracts in `frontend/src/types`, polling and workflow presentation in `frontend/src/features/documents`, and shared form and preview components in `frontend/src/components`. Markdown supports tables and code, skips raw HTML, sanitizes rendered nodes, and blocks embedded images and unsafe link protocols.

The compact workspace places the workflow above the prompt and preview. At desktop widths, the prompt sits beside a wider preview, with review feedback below the draft. At narrower widths the panels stack, and on phones the four workflow stages wrap into two columns. Execution history starts collapsed. The dark theme uses slate surfaces and indigo controls with visible keyboard focus. Tailwind CSS v4 utilities are in the React components, and `frontend/src/index.css` imports Inter with a system sans-serif fallback. The workflow indicator respects reduced-motion preferences.

## API

Visit http://127.0.0.1:8000/docs for schemas. JSON generation and revision bodies are limited to 32 KiB.

| Method and path | Request and response |
| --- | --- |
| `POST /agent` | Existing synchronous contract. Send `{"request":"Write an onboarding guide."}`. Returns the plan, stage history, final review status, and optional download URL. |
| `POST /runs` | Same prompt payload. Returns HTTP 202 and a run snapshot. Prompts must contain 5–5,000 characters after trimming. |
| `GET /runs/{id}` | Current run snapshot. Poll while status is `running`. Missing and expired runs return 404. |
| `POST /runs/{id}/revisions` | Send `{"expected_version":1,"instructions":"Add a checklist."}`. Returns HTTP 202 for an admitted revision. Instructions must contain 5–2,000 characters after trimming. The version must be a positive integer. Busy, missing-draft, and stale-version conflicts return 409. |
| `GET /documents/{key}` | Downloads the DOCX with a `Content-Disposition` attachment filename. Existing managed and legacy links remain valid subject to their retention rules. |
| `GET /health` | Reports whether the API is running. |

A run snapshot includes an opaque ID, operation correlation ID, operation type, status, current operation stages, and an optional draft and error. Stage events report running, completed, or failed execution. The UI displays pending stages before they have executed. Successful operations return `completed` or `needs_attention` with draft metadata, review feedback, and any eligible download URL. When a revision exhausts its automatic attempts and an approved draft already exists, the snapshot retains that draft and records the rejected revision?s feedback in the latest review stage. While a requested revision runs, the API continues to serve the previous reviewed draft. Versions start at 1 and advance once per completed edit in a committed draft cycle. The cumulative revision count is the draft version minus one. The automatic count records edits within the latest committed cycle.

Admission failures return HTTP 503. A synchronous deadline returns 504. After a run has been accepted, later failures appear in the polled snapshot as `failed` or `timeout` with a safe message and equivalent HTTP status. Responses include a server-generated `X-Correlation-ID`. Generation logs record stage, event, correlation ID, and review diagnostics such as response length and validation outcome.

## Local storage and limits

Keep the application on loopback under your own OS account and keep the output directory private. Prompts and drafts are sent to Groq during generation. Anyone with access to the local API and an opaque run ID or download URL can retrieve that resource. Logs use server-generated correlation IDs, stage names, and event labels. The startup command disables raw HTTP access logging.

Runs live in a bounded in-memory store shared by generation and revision endpoints. A run has a sliding expiration from completion of its last admitted operation. Polling does not renew it. Active runs are retained until their operation ends. A server restart or development reload loses run previews, status and revision state. The React page keeps the current run while the page is open.

Managed DOCX files live under `outputs/managed-v2/<id>/` and survive process restarts until they expire. The export store publishes completed files atomically and preserves legacy DOCX files directly under `outputs/`. A process crash during a write can leave an unpublished temporary file.

Both generation APIs and revisions share one worker pool. A timed-out blocking provider call can keep its worker slot until the call exits. Closing the browser or interrupting polling does not cancel backend work. Use one FastAPI worker so run state and admission limits stay in a single process.

| Backend environment variable | Default | Purpose |
| --- | --- | --- |
| `GROQ_API_KEY` | Required | Backend provider credential |
| `GROQ_MODEL` | `openai/gpt-oss-20b` | Groq model |
| `DRAFTFLOW_GENERATION_CAPACITY` | 2 | Maximum concurrent generation and revision workers |
| `DRAFTFLOW_GENERATION_TIMEOUT_SECONDS` | 240 | Deadline per admitted operation |
| `DRAFTFLOW_RUN_CAPACITY` | 64 | Maximum retained run records |
| `DRAFTFLOW_RUN_TTL_SECONDS` | 3600 | Run lifetime after operation completion |
| `DRAFTFLOW_ARTIFACT_TTL_SECONDS` | 86400 | Managed DOCX lifetime and Gradio cache retention |
| `DRAFTFLOW_CLEANUP_INTERVAL_SECONDS` | 300 | Interval between cleanup sweeps |

## Tests

After syncing dependencies, run the backend suite with the provider mocked:

```bash
uv run --offline --no-sync python -m pytest -q
```

The test suite supplies a dummy credential and fails any unmocked provider call. For frontend verification:

```bash
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build
cd frontend
npx playwright install chromium
npm test
```

Playwright runs Vite and a separate FastAPI server with a mocked provider on ports 5177 and 8017. To use installed Microsoft Edge, set `DRAFTFLOW_TEST_BROWSER=msedge`. Set `DRAFTFLOW_TEST_PYTHON` if the test server should use an existing interpreter command instead of `uv run --offline --no-sync python`.

GitHub Actions runs the offline backend suite, TypeScript, ESLint, the production build, and Playwright on Chromium with mocked provider responses.

## Manual Groq smoke test

Run this checklist only after authorizing provider quota use. Use a test account and a synthetic prompt. One document can make several provider calls across planning, drafting, review, and revisions.

1. Configure `GROQ_API_KEY` and the intended `GROQ_MODEL` in the backend environment, then start FastAPI and React. Confirm that the workspace opens and `/health` responds.
2. Submit one short prompt such as “Write a one-page onboarding guide for a fictional team. Include a checklist.” Confirm that the workspace shows actual stage changes and reaches a terminal state.
3. Verify that the review verdict and draft version agree. If the result needs attention, confirm that feedback appears and Word export is unavailable for that draft.
4. Submit one short revision if quota permits. Verify that the next reviewed version reflects the request and that the previous draft remains available while the revision runs.
5. When a draft passes review, download the Word file and open it. Check that its title, content, and filename match the approved draft.
6. Inspect the generation logs for correlation IDs and stage events. Check that prompts, generated content, and credentials stay out of logs. Record the observed result and stop the backend.
