import type { Run, Stage, Step } from '../../types/run'

const stageLabel: Record<Stage, string> = {
  planning: 'Plan',
  draft_content: 'Draft',
  review_content: 'Review',
  revise_content: 'Automatic revision',
  revise_requested: 'Requested revision',
  create_document: 'Export',
}

const stateStyle = {
  pending: 'text-slate-300',
  running: 'text-indigo-200',
  completed: 'text-emerald-300',
  failed: 'text-rose-300',
}

export function WorkflowPanel({ run }: { run: Run | null }) {
  const stages = run?.stages ?? []
  const expected: Stage[] = run?.operation === 'revision'
    ? ['revise_requested', 'review_content', 'create_document']
    : ['planning', 'draft_content', 'review_content', 'create_document']
  const pending = !run || run.status === 'running'
    ? expected.filter(stage => !stages.some(step => step.stage === stage)) : []
  const rows: (Omit<Step, 'status'> & { status: Step['status'] | 'pending' })[] = [
    ...stages,
    ...pending.map(stage => ({
      stage, status: 'pending' as const, description: null, draft_version: null, automatic_revision: null, review: null,
    })),
  ]
  return <>
    <h2 id="workflow-title" className="text-lg font-semibold">Workflow</h2>
    <ol aria-live="polite" aria-relevant="additions text" className="mt-4 divide-y divide-slate-700">
      {rows.map((step, index) => <li key={index} className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
        <span aria-hidden="true" className={`mt-1.5 size-2.5 shrink-0 rounded-full border border-current ${stateStyle[step.status]} ${step.status === 'running' ? 'bg-current motion-safe:animate-pulse' : ''}`} />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-slate-100">{stageLabel[step.stage]}{step.automatic_revision !== null ? ` ${step.automatic_revision}` : ''}</p>
          {step.description && <p className="mt-1 text-sm leading-5 wrap-anywhere text-slate-300">{step.description}</p>}
          {step.draft_version !== null && <p className="mt-1 text-sm text-slate-300">
            Version {step.draft_version}{step.review ? ` · Review ${step.review.outcome}` : ''}
          </p>}
        </div>
        <span className={`text-sm capitalize ${stateStyle[step.status]}`}>{step.status}</span>
      </li>)}
    </ol>
  </>
}
