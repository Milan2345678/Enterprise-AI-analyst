import { useCallback, useEffect, useState } from 'react'
import { getCampaigns, getKpis, getRevenue, getTopProducts } from '../api/client'
import type {
  CampaignPerformance,
  KpiSummary,
  ProductPerformance,
  RevenuePoint,
} from '../types/analytics'

interface Resource<T> {
  data: T | null
  error: string | null
  loading: boolean
}

const initialResource = <T,>(): Resource<T> => ({
  data: null,
  error: null,
  loading: true,
})

export function useDashboardData(days: number) {
  const [kpis, setKpis] = useState<Resource<KpiSummary>>(initialResource)
  const [revenue, setRevenue] = useState<Resource<RevenuePoint[]>>(initialResource)
  const [products, setProducts] = useState<Resource<ProductPerformance[]>>(initialResource)
  const [campaigns, setCampaigns] = useState<Resource<CampaignPerformance[]>>(initialResource)

  const refresh = useCallback((signal?: AbortSignal) => {
    const load = async <T,>(
      fetcher: (range: number, abort?: AbortSignal) => Promise<T>,
      setter: (value: Resource<T>) => void,
    ) => {
      setter({ data: null, error: null, loading: true })
      try {
        setter({ data: await fetcher(days, signal), error: null, loading: false })
      } catch (error) {
        if (signal?.aborted) return
        setter({
          data: null,
          error: error instanceof Error ? error.message : 'The data could not be loaded.',
          loading: false,
        })
      }
    }

    void load(getKpis, setKpis)
    void load(getRevenue, setRevenue)
    void load(getTopProducts, setProducts)
    void load(getCampaigns, setCampaigns)
  }, [days])

  useEffect(() => {
    const controller = new AbortController()
    refresh(controller.signal)
    return () => controller.abort()
  }, [refresh])

  return { kpis, revenue, products, campaigns, refresh }
}
