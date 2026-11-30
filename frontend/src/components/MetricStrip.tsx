import type { KpiSummary } from '../types/analytics'

interface MetricStripProps {
  data: KpiSummary | null
  loading: boolean
  error: string | null
}

const currency = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
})

const metrics = [
  { label: 'Revenue', key: 'revenue', format: (value: number) => currency.format(value) },
  { label: 'Orders', key: 'orders', format: (value: number) => value.toLocaleString() },
  { label: 'Return on ad spend', key: 'roas', format: (value: number) => `${value.toFixed(2)}×` },
  { label: 'Ad spend', key: 'spend', format: (value: number) => currency.format(value) },
] as const

export function MetricStrip({ data, loading, error }: MetricStripProps) {
  if (error) {
    return <p className="inline-error" role="alert">Metrics could not be loaded: {error}</p>
  }

  return (
    <dl className="metric-strip" aria-label="Key retail metrics">
      {metrics.map((metric) => (
        <div className="metric-item" key={metric.key}>
          <dt>{metric.label}</dt>
          <dd className={loading ? 'metric-value is-loading' : 'metric-value'}>
            {loading ? <span className="skeleton-value" aria-label="Loading metric" /> : metric.format(data?.[metric.key] ?? 0)}
          </dd>
        </div>
      ))}
    </dl>
  )
}
