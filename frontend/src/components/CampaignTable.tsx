import type { CampaignPerformance } from '../types/analytics'

interface CampaignTableProps {
  data: CampaignPerformance[] | null
  loading: boolean
  error: string | null
  onRetry: () => void
}

const currency = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
})

export function CampaignTable({ data, loading, error, onRetry }: CampaignTableProps) {
  return (
    <section className="panel campaign-panel" aria-labelledby="campaigns-title">
      <div className="panel-heading">
        <div>
          <h2 id="campaigns-title">Campaign performance</h2>
          <p>Spend, attributed sales and return</p>
        </div>
        {data && <span className="row-count">{data.length} campaigns</span>}
      </div>
      {loading ? (
        <div className="table-skeleton" aria-label="Loading campaign performance">
          <span /><span /><span /><span />
        </div>
      ) : error ? (
        <div className="panel-state" role="alert">
          <p>Campaign data could not be loaded. {error}</p>
          <button type="button" className="text-button" onClick={onRetry}>Try again</button>
        </div>
      ) : !data?.length ? (
        <div className="panel-state"><p>No campaign activity is available for this period.</p></div>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">Campaign</th>
                <th scope="col">Channel</th>
                <th scope="col" className="number-cell">Spend</th>
                <th scope="col" className="number-cell">Sales</th>
                <th scope="col" className="number-cell">ROAS</th>
              </tr>
            </thead>
            <tbody>
              {data.map((campaign) => (
                <tr key={campaign.id}>
                  <th scope="row" data-label="Campaign">{campaign.name}</th>
                  <td data-label="Channel">{campaign.channel}</td>
                  <td data-label="Spend" className="number-cell">{currency.format(campaign.spend)}</td>
                  <td data-label="Sales" className="number-cell">{currency.format(campaign.sales)}</td>
                  <td data-label="ROAS" className="number-cell roas-cell">{campaign.roas.toFixed(2)}×</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
