import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { RevenuePoint } from '../types/analytics'

interface RevenueChartProps {
  data: RevenuePoint[] | null
  loading: boolean
  error: string | null
  onRetry: () => void
}

const currency = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
})

function ChartSkeleton() {
  return (
    <div className="chart-skeleton" aria-label="Loading revenue chart">
      <span /><span /><span /><span />
    </div>
  )
}

export function RevenueChart({ data, loading, error, onRetry }: RevenueChartProps) {
  return (
    <section className="panel revenue-panel" aria-labelledby="revenue-title">
      <div className="panel-heading">
        <div>
          <h2 id="revenue-title">Revenue over time</h2>
          <p>Daily completed order value</p>
        </div>
        {data && <span className="chart-total">{currency.format(data.reduce((sum, point) => sum + point.revenue, 0))}</span>}
      </div>
      {loading ? <ChartSkeleton /> : error ? (
        <div className="panel-state" role="alert">
          <p>Revenue could not be loaded. {error}</p>
          <button type="button" className="text-button" onClick={onRetry}>Try again</button>
        </div>
      ) : !data?.length ? (
        <div className="panel-state"><p>No revenue records are available for this period.</p></div>
      ) : (
        <div className="chart-wrap" role="img" aria-label="Revenue line chart by day">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 12, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--color-rule)" />
              <XAxis
                dataKey="date"
                tickFormatter={(value: string) => new Date(`${value}T00:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}
                tick={{ fill: 'var(--color-muted)', fontSize: 12 }}
                tickLine={false}
                axisLine={false}
                minTickGap={28}
              />
              <YAxis
                tickFormatter={(value: number) => `$${Math.round(value / 1000)}k`}
                tick={{ fill: 'var(--color-muted)', fontSize: 12 }}
                tickLine={false}
                axisLine={false}
                width={48}
              />
              <Tooltip
                cursor={{ stroke: 'var(--color-rule-2)' }}
                contentStyle={{
                  background: 'var(--color-paper-2)',
                  border: '1px solid var(--color-rule)',
                  borderRadius: 'var(--radius-card)',
                  color: 'var(--color-ink)',
                }}
                labelFormatter={(value) => new Date(`${value}T00:00:00`).toLocaleDateString('en-US', { month: 'long', day: 'numeric' })}
                formatter={(value) => [currency.format(Number(value)), 'Revenue']}
              />
              <Line
                type="monotone"
                dataKey="revenue"
                name="Revenue"
                stroke="var(--color-accent)"
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 4, fill: 'var(--color-accent)', stroke: 'var(--color-paper)' }}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  )
}
