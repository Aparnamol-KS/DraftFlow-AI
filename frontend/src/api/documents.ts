import type { Run } from '../types/run'

export class ApiError extends Error {
  status: number
  correlationId: string | null

  constructor(message: string, status: number, correlationId: string | null) {
    super(message)
    this.status = status
    this.correlationId = correlationId
  }
}

export function errorMessage(error: unknown) {
  if (!(error instanceof ApiError)) return 'Could not reach DraftFlow AI. Check your connection and try again.'
  return error.correlationId ? `${error.message} Reference ${error.correlationId}.` : error.message
}

async function request(path: string, init?: RequestInit) {
  const response = await fetch(path, { cache: 'no-store', ...init })
  if (response.ok) return response
  const body = await response.json().catch(() => null)
  const detail: unknown = body?.detail
  const messages: Record<number, string> = {
    404: 'This item expired or could not be found.',
    413: 'The request is too large.',
    422: 'Check the instructions and submit again.',
    502: 'The AI provider could not complete the request.',
    503: 'The service is busy. Try again in a moment.',
    504: 'The operation timed out. Try again in a moment.',
  }
  const message = typeof detail === 'string' ? detail
    : detail && typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string'
      ? detail.message : messages[response.status] ?? 'DraftFlow AI could not complete the request.'
  throw new ApiError(message, response.status, response.headers.get('X-Correlation-ID'))
}

async function runRequest(path: string, init?: RequestInit): Promise<Run> {
  const response = await request(path, init)
  return response.json()
}

function post(body: object): RequestInit {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

export const startRun = (prompt: string) => runRequest('/runs', post({ request: prompt }))
export const readRun = (id: string, signal?: AbortSignal) =>
  runRequest(`/runs/${encodeURIComponent(id)}`, { signal })
export const reviseRun = (id: string, version: number, instructions: string) =>
  runRequest(`/runs/${encodeURIComponent(id)}/revisions`, post({ expected_version: version, instructions }))

export async function downloadWord(path: string) {
  if (!/^\/documents\/[a-f0-9]{32}$/.test(path)) {
    throw new ApiError('This Word download is unavailable.', 404, null)
  }
  const response = await request(path)
  const disposition = response.headers.get('Content-Disposition') ?? ''
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition)?.[1]
  let filename = /filename="([^"]+)"/i.exec(disposition)?.[1] ?? 'DraftFlow.docx'
  if (encoded) {
    try {
      filename = decodeURIComponent(encoded)
    } catch {
      // Keep the ordinary attachment filename if encoding is invalid.
    }
  }
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = filename.replace(/[\\/]/g, '_')
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
