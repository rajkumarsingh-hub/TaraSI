// Typed subset of Tara's local /api/* surface (item 4).
//
// The full API has ~50 endpoints reached through the tauriBridge fetch shim
// (packaged app) or the Vite /api proxy (browser dev); most call sites still
// parse `response.json()` untyped. This module types the endpoints that are
// already migrated and provides apiGet/apiPost so new call sites get a typed
// response plus the house error convention in one place: a non-2xx JSON body
// carries { error } (sometimes { message }), which becomes the Error message,
// with `status` and the raw `data` attached for callers that need them.
//
// Types describe only the fields the frontend actually reads; index
// signatures keep unmodelled fields accessible as `unknown` instead of
// pretending the payload is fully known. Extend per endpoint as call sites
// migrate — do not weaken these to `any`.

export type ApiErrorBody = {
  error?: string
  message?: string
  detail?: string
}

export class ApiError extends Error {
  status: number
  data: ApiErrorBody
  constructor(message: string, status: number, data: ApiErrorBody) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.data = data
  }
}

async function apiRequest<T>(
  url: string,
  init: RequestInit,
  fallbackMessage: string,
): Promise<T> {
  const response = await fetch(url, { cache: 'no-store', ...init })
  const data = (await response.json()) as T & ApiErrorBody
  if (!response.ok) {
    throw new ApiError(data.error || data.message || fallbackMessage, response.status, data)
  }
  return data
}

export function apiGet<T>(url: string, fallbackMessage = 'The request could not be completed.'): Promise<T> {
  return apiRequest<T>(url, {}, fallbackMessage)
}

export function apiPost<T>(
  url: string,
  body: unknown,
  fallbackMessage = 'The request could not be completed.',
): Promise<T> {
  return apiRequest<T>(
    url,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    fallbackMessage,
  )
}

// GET /api/pipelines/queue
export type PipelineQueueItem = {
  job_id: string
  kind: string
  name: string
  status: 'running' | 'queued'
}
export type PipelineQueueResponse = {
  pipelines?: PipelineQueueItem[]
}

// GET /api/jobs/:id?cursor=  and  POST /api/turn
// Both payloads are passed through to the workspace controller, which reads
// job progress fields incrementally; only the stable envelope is modelled.
export type ChatJobResponse = {
  job_id?: string
  status?: string
  cursor?: number
  [key: string]: unknown
}
export type TurnStartResponse = {
  job_id?: string
  status?: string
  [key: string]: unknown
}

// GET /api/settings (subset read by settings/chat components)
export type WebSearchSettings = {
  provider: string
  country: string
  google_cx: string
  google_configured: boolean
  brave_configured: boolean
}
export type SettingsResponse = {
  model?: string
  web_permissions?: Record<string, boolean>
  web_search?: Partial<WebSearchSettings>
  ai_model_capabilities?: unknown
  [key: string]: unknown
}
export type SettingsUpdateResponse = ApiErrorBody & {
  [key: string]: unknown
}

// GET /api/conversations
export type ConversationSummary = {
  id: string
  title?: string
  kind?: string
  message_count?: number
  [key: string]: unknown
}
export type ConversationsResponse = {
  conversations?: ConversationSummary[]
}

// GET /api/video/projects
export type VideoProjectSummary = {
  id: string
  title?: string
  status?: string
  [key: string]: unknown
}
export type VideoProjectsResponse = {
  projects?: VideoProjectSummary[]
}
