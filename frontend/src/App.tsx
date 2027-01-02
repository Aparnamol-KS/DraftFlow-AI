import { InstructionsForm } from './components/InstructionsForm'
import { MarkdownPreview } from './components/MarkdownPreview'
import { WorkflowPanel } from './features/documents/WorkflowPanel'
import { useWorkspace } from './features/documents/useWorkspace'

const panel = 'min-w-0 rounded-xl border border-slate-700 bg-slate-900 p-5 sm:p-6'
const secondaryButton = 'rounded-lg border border-slate-600 px-4 py-2.5 text-sm font-semibold text-slate-100 hover:bg-slate-800 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-indigo-300 disabled:opacity-60'

export default function App() {
  const workspace = useWorkspace()
  const { run } = workspace
  const draft = run?.draft
  const status = run?.status
  const finalReview = status === 'needs_attention' ? run?.stages.at(-1)?.review : undefined
  const review = finalReview ?? draft?.review

  return (
    <div className="min-h-dvh bg-slate-950 font-sans text-slate-100 scheme-dark">
      <header className="border-b border-slate-800 bg-slate-900">
        <div className="mx-auto flex max-w-[96rem] flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 sm:px-8">
          <div className="flex shrink-0 items-center gap-2">
            <span aria-hidden="true" className="grid size-8 place-items-center rounded-lg border border-indigo-400/40 bg-indigo-400/15 text-base font-bold text-indigo-200">D</span>
            <span className="text-sm font-bold tracking-tight sm:text-base">DraftFlow AI</span>
          </div>
          <h1 className="border-l border-slate-700 pl-3 text-sm leading-5 font-medium text-slate-300 sm:text-base">Document workspace</h1>
        </div>
      </header>
      <main className="mx-auto max-w-[96rem] px-4 py-3 sm:px-8 sm:py-4">
        <section className="mb-3 min-w-0 rounded-xl border border-slate-700 bg-slate-900 px-2.5 py-1.5 sm:px-4 sm:py-2" aria-labelledby="workflow-title">
          <WorkflowPanel run={run} />
        </section>
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(19rem,1fr)_minmax(0,2fr)]">
          <div className="grid min-w-0 gap-4">
            <section className={panel} aria-label="Create document">
              <InstructionsForm
                label="Document prompt"
                help="Describe what you need. Include the intended audience and any required sections."
                placeholder="Write an onboarding guide for new team members. Include a first-week checklist."
                limit={5000}
                button={workspace.submitting ? 'Submitting…' : 'Generate document'}
                busy={workspace.busy}
                onSubmit={text => void workspace.submit(text)}
              />
            </section>
          </div>
          <div className="grid min-w-0 gap-4">
            <section className={panel} aria-labelledby="preview-title">
              <h2 id="preview-title" className="text-lg font-semibold">Draft preview</h2>
              {workspace.error && <p role="alert" className="mt-4 rounded-lg border border-rose-800 bg-rose-950/40 p-3 text-sm leading-6 text-rose-200">{workspace.error}</p>}
              {workspace.pollError && <div className="mt-4 rounded-lg border border-amber-800 bg-amber-950/30 p-3 text-sm leading-6 text-amber-200">
                <p role="alert">{workspace.pollError}</p>
                {workspace.running && <button type="button" className={`mt-2 ${secondaryButton}`} onClick={workspace.resume}>Resume status updates</button>}
              </div>}
              {run?.error && <p role="alert" className="mt-4 rounded-lg border border-rose-800 bg-rose-950/40 p-3 text-sm leading-6 text-rose-200">
                {run.error.message} {draft && 'Your previous draft is still available. '}Reference {run.correlation_id}.
              </p>}
              {draft ? <>
                <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-sm text-slate-300">
                  <span>Version {draft.draft_version}</span>
                  <span>{draft.revision_count} {draft.revision_count === 1 ? 'revision' : 'revisions'}</span>
                  <span>{draft.automatic_revisions} automatic in last draft cycle</span>
                </div>
                <article className="mt-4 min-w-0 rounded-lg border border-slate-700 bg-slate-950/65 p-4 sm:p-6">
                  <p className="mb-2 text-sm font-medium text-indigo-200">{draft.document_type}</p>
                  <h3 className="mb-4 text-2xl font-bold wrap-anywhere">{draft.title}</h3>
                  <MarkdownPreview source={draft.markdown} />
                  {draft.assumptions.length > 0 && <div className="mt-6 border-t border-slate-700 pt-4">
                    <h4 className="font-semibold">Assumptions</h4>
                    <ul className="mt-2 list-disc space-y-1 pl-5 leading-7 text-slate-300">{draft.assumptions.map((item, index) => <li key={index}>{item}</li>)}</ul>
                  </div>}
                </article>
                {draft.document_url && <button
                  type="button"
                  className={`mt-4 ${secondaryButton}`}
                  disabled={workspace.downloading}
                  onClick={() => { if (draft.document_url) void workspace.saveWord(draft.document_url) }}
                >{workspace.downloading ? 'Preparing download…' : 'Download Word document'}</button>}
                {workspace.downloadError && <p role="alert" className="mt-3 text-sm leading-6 text-rose-300">{workspace.downloadError}</p>}
              </> : <div className="mt-4 flex min-h-48 flex-col items-center justify-center rounded-lg border border-dashed border-slate-700 bg-slate-950/65 px-5 py-8 text-center">
                <p className="font-semibold">{workspace.busy ? 'Preparing your document' : 'No draft to preview'}</p>
                <p className="mt-1 max-w-sm text-sm leading-6 text-slate-300">{workspace.busy
                  ? 'Follow the workflow to see which stage is running.'
                  : 'Submit a prompt to start drafting.'}</p>
              </div>}
            </section>
            <section className={panel} aria-labelledby="review-title">
              <h2 id="review-title" className="text-lg font-semibold">Review feedback</h2>
              {draft && review ? <>
                <p className={`mt-2 text-sm font-semibold ${review.outcome === 'passed' ? 'text-emerald-300' : 'text-amber-300'}`}>
                  Version {review.draft_version} · {review.outcome === 'passed' ? 'Passed review' : 'Needs attention'}
                </p>
                <p className="mt-2 whitespace-pre-wrap wrap-anywhere leading-7 text-slate-300">
                  {review.feedback || 'This version passed the automated review.'}
                </p>
                {review.outcome === 'failed' && <p className="mt-2 text-sm leading-6 text-amber-200">
                  The automatic revision limit was reached. {draft.review.outcome === 'passed'
                    ? `Version ${draft.draft_version} is still available to preview and download.`
                    : 'Request another revision before exporting.'}
                </p>}
                <div className="mt-5 border-t border-slate-700 pt-5">
                  <InstructionsForm
                    key={run.id}
                    label="Revision instructions"
                    help={workspace.unavailable ? 'This run expired. Generate a new document to request a revision.' : 'Describe what you want to change in this version’s content.'}
                    placeholder="Shorten the introduction and add a checklist."
                    limit={2000}
                    button="Request revision"
                    busy={workspace.busy || workspace.unavailable}
                    onSubmit={text => void workspace.submit(text, draft.draft_version)}
                  />
                </div>
              </> : <p className="mt-2 text-sm leading-6 text-slate-300">Feedback appears when a reviewed draft is available.</p>}
            </section>
          </div>
        </div>
      </main>
    </div>
  )
}
