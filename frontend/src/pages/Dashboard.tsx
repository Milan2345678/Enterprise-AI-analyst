import { useState } from 'react'
import { Activity, RefreshCw, ShoppingBag } from 'lucide-react'
import { CampaignTable } from '../components/CampaignTable'
import { ChatPanel } from '../components/ChatPanel'
import { MetricStrip } from '../components/MetricStrip'
import { RevenueChart } from '../components/RevenueChart'
import { TopProductsChart } from '../components/TopProductsChart'
import { useDashboardData } from '../hooks/useDashboardData'

const ranges = [
  { days: 30, label: 'Last 30 days' },
  { days: 90, label: 'Last 90 days' },
  { days: 365, label: 'Last 12 months' },
]

export function Dashboard() {
  const [days, setDays] = useState(30)
  const { kpis, revenue, products, campaigns, refresh } = useDashboardData(days)

  const refreshAll = () => {
    refresh()
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#overview" aria-label="Retail analyst, overview">
          <span className="brand-mark"><Activity size={17} aria-hidden="true" /></span>
          <span>Retail analyst</span>
        </a>
        <nav className="main-nav" aria-label="Main navigation">
          <a href="#overview" aria-current="page">Overview</a>
          <a href="#campaigns">Campaigns</a>
          <a href="#products">Products</a>
        </nav>
        <div className="topbar-state">
          <span className="connection-label">Read-only data</span>
        </div>
      </header>

      <main id="overview" className="dashboard-main">
        <div className="page-heading">
          <div className="heading-copy">
            <h1>Retail performance</h1>
            <p>Sales and campaign results, with an analyst that shows its work.</p>
          </div>
          <div className="heading-actions">
            <label className="range-control">
              <span className="visually-hidden">Reporting period</span>
              <select value={days} onChange={(event) => setDays(Number(event.target.value))}>
                {ranges.map((range) => (
                  <option value={range.days} key={range.days}>{range.label}</option>
                ))}
              </select>
            </label>
            <button type="button" className="icon-action" onClick={refreshAll} aria-label="Refresh dashboard data">
              <RefreshCw size={17} aria-hidden="true" />
            </button>
          </div>
        </div>

        {kpis.data?.data_mode === 'sample' && (
          <aside className="sample-notice" role="note">
            <span>Example dataset</span>
            <p>Generated retail data for exploring the dashboard and analyst. It is not live business reporting.</p>
          </aside>
        )}

        <MetricStrip data={kpis.data} loading={kpis.loading} error={kpis.error} />

        <div className="evidence-grid">
          <RevenueChart
            data={revenue.data}
            loading={revenue.loading}
            error={revenue.error}
            onRetry={refreshAll}
          />
          <ChatPanel />
        </div>

        <div className="detail-grid">
          <div id="products">
            <TopProductsChart
              data={products.data}
              loading={products.loading}
              error={products.error}
              onRetry={refreshAll}
            />
          </div>
          <div id="campaigns">
            <CampaignTable
              data={campaigns.data}
              loading={campaigns.loading}
              error={campaigns.error}
              onRetry={refreshAll}
            />
          </div>
        </div>

        <footer className="dashboard-footer">
          <span><ShoppingBag size={15} aria-hidden="true" /> Retail analyst</span>
          <p>Read-only analytics workspace</p>
        </footer>
      </main>
    </div>
  )
}
