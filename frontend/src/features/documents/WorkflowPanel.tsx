import { useState } from 'react'
import type { Run, RunStatus, Stage, Step } from '../../types/run'

const stageLabel: Record<Stage, string> = {
  planning: 'Plan',
  draft_content: 'Draft',
  review_content: 'Review',
  revise_content: 'Automatic revision',
  revise_requested: 'Requested revision',
  create_document: 'Export',
}

const runStatus: Record<RunStatus, { label: string; color: string }> = {
  running: { label: 'In progress', color: 'text-indigo-200' },
  completed: { label: 'Completed', color: 'text-emerald-300' },
  needs_attention: { label: 'Needs attention', color: 'text-amber-300' },
  failed: { label: 'Failed', color: 'text-rose-300' },
  timeout: { label: 'Timed out', color: 'text-rose-300' },
}

const stepStatus = {
  pending: { label: 'Pending', icon: '○', color: 'text-slate-300' },
  running: { label: 'Running', icon: '◌', color: 'text-indigo-200' },
  completed: { label: 'Completed', icon: '✓', color: 'text-emerald-300' },
  failed: { label: 'Failed', icon: '×', color: 'text-rose-300' },
  changes: { label: 'Changes requested', icon: '!', color: 'text-amber-300' },
  reused: { label: 'Reused', icon: '✓', color: 'text-emerald-300' },
  skipped: { label: 'Not reached', icon: '–', color: 'text-slate-300' },
}

const summary: { label: string; stages: Stage[] }[] = [
  { label: 'Plan', stages: ['planning'] },
  { label: 'Draft', stages: ['draft_content', 'revise_requested', 'revise_content'] },
  { label: 'Review', stages: ['review_content'] },
  { label: 'Export', stages: ['create_document'] },
]

function getStepState(run: Run | null, label: string, step: Step | undefined) {
  if (step?.status === 'completed' && step.review?.outcome === 'failed') return 'changes'
  if (step) return step.status
  if (label === 'Plan' && run?.operation === 'revision') return 'reused'
  return run && run.status !== 'running' ? 'skipped' : 'pending'
}

export function WorkflowPanel({ run }: { run: Run | null }) {
  const [historyOpen, setHistoryOpen] = useState(false)
  const stages = run?.stages ?? []
  const status = run ? runStatus[run.status] : undefined
  const automaticRevisions = stages.filter(step => step.stage === 'revise_content').length
  const requestedRevision = run?.operation === 'revision'

  return <>
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <h2 id="workflow-title" className="text-sm font-semibold">Workflow</h2>
      {status && <span role="status" className={`rounded-full border border-current/30 px-2 text-sm leading-5 font-semibold ${status.color}`}>
        {status.label}
      </span>}
      {requestedRevision && <span className="text-sm text-slate-300">Requested revision</span>}
      {automaticRevisions > 0 && <span className="text-sm text-slate-300">
        {automaticRevisions} automatic {automaticRevisions === 1 ? 'revision' : 'revisions'}
      </span>}
      {stages.length > 0 && <button type="button" aria-expanded={historyOpen} aria-controls="workflow-history"
        onClick={() => setHistoryOpen(open => !open)}
        className="ml-auto inline-flex min-h-7 items-center gap-1.5 rounded px-1 text-sm font-semibold text-indigo-200 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-300">
        Execution history ({stages.length})
        <span aria-hidden="true" className={`inline-block size-1.5 border-r border-b border-current ${historyOpen ? 'rotate-225' : 'rotate-45'}`} />
      </button>}
    </div>
    <ol role="list" aria-label="Workflow progress" aria-live="polite"
      className="mt-1.5 grid grid-cols-2 gap-x-2 gap-y-1 border-t border-slate-700/80 pt-1.5 sm:grid-cols-4 sm:gap-x-4">
      {summary.map(({ label, stages: group }) => {
        const latest = stages.findLast(step => group.includes(step.stage))
        const state = getStepState(run, label, latest)
        const { label: statusLabel, icon, color } = stepStatus[state]
        return <li key={label} aria-current={state === 'running' ? 'step' : undefined}
          className={`flex min-w-0 items-center gap-1.5 rounded-md px-1 py-0.5 sm:gap-2 sm:px-1.5 sm:py-1 ${state === 'running' ? 'bg-indigo-950/65' : ''}`}>
          <span aria-hidden="true" className={`grid size-5 shrink-0 place-items-center rounded-full border border-current/40 text-sm font-semibold ${color} ${state === 'running' ? 'motion-safe:animate-pulse' : ''}`}>
            {icon}
          </span>
          <div className="flex min-w-0 flex-wrap items-baseline gap-x-1.5 text-sm leading-5 sm:gap-x-2">
            <span className="font-semibold text-slate-100">{label}</span>
            <span className={color}>{statusLabel}</span>
          </div>
        </li>
      })}
    </ol>
    {stages.length > 0 && <ol id="workflow-history" role="list" aria-label="Execution history" hidden={!historyOpen}
      className="mt-1.5 divide-y divide-slate-700 border-t border-slate-700/80">
      {stages.map((step, index) => <li key={index} className="flex items-start justify-between gap-3 py-2">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-slate-100">{stageLabel[step.stage]}{step.automatic_revision !== null ? ` ${step.automatic_revision}` : ''}</p>
          {step.description && <p className="mt-1 text-sm leading-5 wrap-anywhere text-slate-300">{step.description}</p>}
          {step.draft_version !== null && <p className="mt-1 text-sm text-slate-300">
            Version {step.draft_version}{step.review ? ` · Review ${step.review.outcome}` : ''}
          </p>}
        </div>
        <span className={`shrink-0 text-sm ${stepStatus[step.status].color}`}>{stepStatus[step.status].label}</span>
      </li>)}
    </ol>}
  </>
}
