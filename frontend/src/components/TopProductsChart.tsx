import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { ProductPerformance } from '../types/analytics'

interface TopProductsChartProps {
  data: ProductPerformance[] | null
  loading: boolean
  error: string | null
  onRetry: () => void
}

const currency = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
})

export function TopProductsChart({ data, loading, error, onRetry }: TopProductsChartProps) {
  return (
    <section className="panel products-panel" aria-labelledby="products-title">
      <div className="panel-heading">
        <div>
          <h2 id="products-title">Products leading sales</h2>
          <p>Ranked by completed order revenue</p>
        </div>
      </div>
      {loading ? (
        <div className="list-skeleton" aria-label="Loading top products">
          <span /><span /><span /><span /><span />
        </div>
      ) : error ? (
        <div className="panel-state" role="alert">
          <p>Product data could not be loaded. {error}</p>
          <button type="button" className="text-button" onClick={onRetry}>Try again</button>
        </div>
      ) : !data?.length ? (
        <div className="panel-state"><p>No product sales are available for this period.</p></div>
      ) : (
        <div className="products-chart" role="img" aria-label="Top products by revenue">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.slice(0, 5)} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 0 }}>
              <CartesianGrid horizontal={false} stroke="var(--color-rule)" />
              <XAxis
                type="number"
                tickFormatter={(value: number) => `$${Math.round(value / 1000)}k`}
                tick={{ fill: 'var(--color-muted)', fontSize: 12 }}
                tickLine={false}
                axisLine={false}
              />
              <YAxis
                type="category"
                dataKey="name"
                width={140}
                tick={{ fill: 'var(--color-ink-2)', fontSize: 12 }}
                tickLine={false}
                axisLine={false}
              />
              <Tooltip
                cursor={{ fill: 'var(--color-paper-3)' }}
                contentStyle={{
                  background: 'var(--color-paper-2)',
                  border: '1px solid var(--color-rule)',
                  borderRadius: 'var(--radius-card)',
                  color: 'var(--color-ink)',
                }}
                formatter={(value) => [currency.format(Number(value)), 'Revenue']}
              />
              <Bar dataKey="revenue" name="Revenue" fill="var(--color-accent)" maxBarSize={22} radius={[0, 2, 2, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  )
}
