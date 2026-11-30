import type {
  CampaignPerformance,
  ChatResult,
  KpiSummary,
  ProductPerformance,
  RevenuePoint,
} from '../types/analytics'

const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

async function request<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { signal })
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string } | null
    throw new Error(body?.detail ?? `Request failed (${response.status})`)
  }
  return response.json() as Promise<T>
}

export const getKpis = (days: number, signal?: AbortSignal) =>
  request<KpiSummary>(`/api/kpis?days=${days}`, signal)

export const getRevenue = (days: number, signal?: AbortSignal) =>
  request<RevenuePoint[]>(`/api/revenue?days=${days}`, signal)

export const getTopProducts = (days: number, signal?: AbortSignal) =>
  request<ProductPerformance[]>(`/api/top-products?days=${days}`, signal)

export const getCampaigns = (days: number, signal?: AbortSignal) =>
  request<CampaignPerformance[]>(`/api/campaigns?days=${days}`, signal)

export async function streamChat(
  question: string,
  conversationId: string | null,
  conversationToken: string | null,
  onStep: (step: { name: string; message: string }) => void,
): Promise<ChatResult> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (conversationToken) headers.Authorization = `Bearer ${conversationToken}`
  const response = await fetch(`${API_URL}/api/chat/stream`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ question, conversation_id: conversationId }),
  })

  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string } | null
    throw new Error(body?.detail ?? `Analyst request failed (${response.status})`)
  }
  if (!response.body) throw new Error('The analyst stream was unavailable.')

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let result: ChatResult | null = null

  const handleEvent = (block: string) => {
    const lines = block.split(/\r?\n/)
    const eventName = lines.find((line) => line.startsWith('event:'))?.slice(6).trim()
    const data = lines.filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trim())
      .join('\n')
    if (!data) return
    const payload = JSON.parse(data) as ChatResult | { name: string; message: string }
    if (eventName === 'step') onStep(payload as { name: string; message: string })
    if (eventName === 'result') result = payload as ChatResult
    if (eventName === 'error') {
      throw new Error((payload as { message: string }).message)
    }
  }

  while (true) {
    const { done, value } = await reader.read()
    buffer += decoder.decode(value, { stream: !done })
    const blocks = buffer.split(/\r?\n\r?\n/)
    buffer = blocks.pop() ?? ''
    for (const block of blocks) handleEvent(block)
    if (done) break
  }
  if (buffer.trim()) handleEvent(buffer)
  if (!result) throw new Error('The analyst finished without returning an answer.')
  return result
}
