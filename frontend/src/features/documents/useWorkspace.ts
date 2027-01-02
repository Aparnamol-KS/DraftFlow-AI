import { useEffect, useRef, useState } from 'react'
import { ApiError, downloadWord, errorMessage, readRun, reviseRun, startRun } from '../../api/documents'
import type { Run } from '../../types/run'

export function useWorkspace() {
  const [run, setRun] = useState<Run | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [error, setError] = useState('')
  const [pollError, setPollError] = useState('')
  const [downloadError, setDownloadError] = useState('')
  const [pollAttempt, setPollAttempt] = useState(0)
  const submission = useRef(false)
  const download = useRef(false)

  const id = run?.id
  const running = run?.status === 'running'
  const unavailable = Boolean(pollError) && !running
  useEffect(() => {
    if (!id || !running) return
    const controller = new AbortController()
    let timer: number
    async function poll(runId: string) {
      try {
        const next = await readRun(runId, controller.signal)
        if (controller.signal.aborted) return
        setRun(next)
        if (next.status === 'running') timer = window.setTimeout(() => void poll(runId), 700)
      } catch (failure) {
        if (controller.signal.aborted) return
        setPollError(errorMessage(failure))
        if (failure instanceof ApiError && failure.status === 404) {
          setRun(current => current ? { ...current, status: 'failed' } : current)
        }
      }
    }
    timer = window.setTimeout(() => void poll(id), 400)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [id, running, pollAttempt])

  function resume() {
    setPollError('')
    setPollAttempt(attempt => attempt + 1)
  }

  async function submit(text: string, version?: number) {
    if (submission.current || running) return
    submission.current = true
    setSubmitting(true)
    setError('')
    setDownloadError('')
    try {
      const next = version !== undefined && id
        ? await reviseRun(id, version, text)
        : await startRun(text)
      setPollError('')
      setRun(next)
    } catch (failure) {
      setError(errorMessage(failure))
      if (version !== undefined && id && failure instanceof ApiError && failure.status === 409) {
        try {
          setRun(await readRun(id))
        } catch (refreshFailure) {
          setError(errorMessage(refreshFailure))
        }
      }
    } finally {
      submission.current = false
      setSubmitting(false)
    }
  }

  async function saveWord(path: string) {
    if (download.current) return
    download.current = true
    setDownloading(true)
    setDownloadError('')
    try {
      await downloadWord(path)
    } catch (failure) {
      setDownloadError(errorMessage(failure))
    } finally {
      download.current = false
      setDownloading(false)
    }
  }

  return {
    run, running, unavailable, busy: running || submitting, submitting, downloading,
    error, pollError, downloadError, submit, resume, saveWord,
  }
}
