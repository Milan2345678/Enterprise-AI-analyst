export interface KpiSummary {
  revenue: number
  orders: number
  roas: number
  spend: number
  data_mode: 'sample' | 'live'
  period_start: string
  period_end: string
}

export interface RevenuePoint {
  date: string
  revenue: number
  orders: number
}

export interface ProductPerformance {
  name: string
  category: string
  revenue: number
  units: number
}

export interface CampaignPerformance {
  id: number
  name: string
  channel: string
  spend: number
  sales: number
  roas: number
  clicks: number
  impressions: number
  keywords: string[]
  bid_amount: number
}

export interface ChartSeries {
  name: string
  key: string
}

export interface AgentChart {
  type: 'line' | 'bar'
  title: string
  x_key: string
  series: ChartSeries[]
  data: Array<Record<string, string | number>>
  x_axis_label: string
  y_axis_label: string
  value_format: 'currency' | 'count' | 'ratio'
  sort_order: 'asc' | 'desc'
}

export interface QueryPlan {
  intent: 'ranking' | 'aggregate' | 'trend' | 'comparison' | 'explain_change' | 'unsupported' | 'needs_clarification'
  metric?: 'revenue' | 'orders' | 'units' | 'spend' | 'clicks' | 'impressions' | 'roas' | 'aov' | null
  dimension: 'product' | 'category' | 'campaign' | 'customer' | 'date' | 'none'
  direction: 'asc' | 'desc'
  limit: number
  time_window?: { label: string; start_date: string; end_date: string; source: 'relative' | 'explicit' } | null
  comparison_window?: { label: string; start_date: string; end_date: string; source: 'relative' | 'explicit' } | null
  min_threshold?: number | null
  include_zero_sales: boolean
  notes: string[]
}

export interface ChatResult {
  conversation_id: string
  conversation_token: string
  answer: string
  sql?: string | null
  data?: Array<Record<string, unknown>> | null
  truncated?: boolean
  chart?: AgentChart | null
  token_usage?: number
  estimated_cost_usd?: number
  request_id?: string | null
  llm_fallback_used?: boolean
  plan?: QueryPlan | null
  interpretation?: string | null
  needs_clarification?: boolean
  suggestions?: string[]
}

export interface AgentStep {
  name: string
  message: string
}
