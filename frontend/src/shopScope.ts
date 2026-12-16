import { api } from './api'

// 每次操作持有发起时的店铺，同一操作的后续分页、确认和缓存更新不会跟随界面切店。
export function shopScope(shopId: string) {
  function scopedApiUrl(path: string) {
    if (!shopId || !path.startsWith('/api/')) return path
    const url = new URL(path, window.location.origin)
    url.searchParams.set('shop_id', shopId)
    return `${url.pathname}${url.search}${url.hash}`
  }
  return {
    scopedApiUrl,
    shopQueryKey: (...parts: unknown[]) => ['business', shopId, ...parts],
    api: <T>(path: string, init?: RequestInit) => api<T>(scopedApiUrl(path), init),
  }
}
