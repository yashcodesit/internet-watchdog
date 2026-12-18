export type Account = { id: string; email: string }
type NoticeFilters = { exam?: string | null; year?: number | null; session?: number | null }
export const comparisonLabels = {
  baseline:"First reading", changed:"Changes detected", unchanged:"No changes",
  failed:"Check failed", unknown:"Unable to compare",
}
export type PageReport = {
  status:keyof typeof comparisonLabels
  summary:string[]
  changes:string[]
  previous_at:string|null
}
export type Watch = {
  stats?: {count:number; checked_at:string|null; failed:boolean; comparison?: PageReport["status"] | null}
  id: string
  source_id: string
  status: "active" | "paused"
  condition: NoticeFilters & { kind: string; keyword?: string; currency?: string; threshold?: string; operator?: string; in_stock?: boolean; require_in_stock?: boolean; include_product?:boolean }
  interval_seconds: number
  alert_policy: { rearm: boolean; alert_initial: boolean }
  created_at: string
}
export type Source = {
  id: string
  canonical_url: string
  adapter: string
  minimum_interval_seconds: number
  condition_kinds: string[]
}
export type WatchDraft = {
  source_id: string
  condition: { kind: "keyword_appears"; keyword: string } | { kind: "text_changed"; include_product?:boolean }
    | (NoticeFilters & { kind: "result_declared" | "admission_open" })
    | { kind: "numeric_threshold"; threshold: string; currency: string; operator: string; require_in_stock: boolean }
    | { kind: "stock"; in_stock: boolean }
  interval_seconds: number
  alert_policy: { rearm: boolean; alert_initial: boolean }
}
export type Preview = WatchDraft & { source: Source }
export type WatchDetails = {
  watch: Watch
  source: Source | null
  state: "scheduled" | "checking" | "retrying" | "paused" | "failed" | "unavailable" | "unscheduled"
  last_check_at: string | null
  check_count: number
  latest_report?: PageReport | null
  product_status?: string | null
  price_history?: import("./PriceChart").PricePoint[]
  last_error: string | null
  next_check_at: string | null
}
export type Item = { title?: string; text?: string; value?: string; currency?: string; in_stock?: boolean }
export type WatchEvent = {
  id: string
  evidence: {
    changes?: string[]
    condition: Watch["condition"]
    observed_at: string
    previous_at: string | null
    before: Item | null
    after: Item
    source_url: string
  }
}

export function rule({condition}: Pick<Watch, "condition">) {
  if (condition.kind === "keyword_appears") return "Keyword “" + condition.keyword + "”"
  if (condition.kind === "text_changed") return condition.include_product ? "Website updates" : "Text changes"
  if (condition.kind === "result_declared" || condition.kind === "admission_open") {
    const label = condition.kind === "result_declared" ? "Exam result declaration published" : "Admissions or registration open"
    return [label, condition.exam, condition.year, condition.session && "Session " + condition.session].filter(Boolean).join(" · ")
  }
  if (condition.kind === "stock") return condition.in_stock ? "Back in stock" : "Out of stock"
  if (condition.kind === "numeric_threshold") {
    const comparison = ({lt:"below", lte:"at or below", gt:"above", gte:"at or above"} as Record<string,string>)[condition.operator ?? "lt"]
    return `Price ${comparison} ${condition.currency} ${condition.threshold}${condition.require_in_stock ? " and in stock" : ""}`
  }
  return condition.kind.replaceAll("_", " ")
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, payload?: object, method: "POST" | "PATCH" | "DELETE" = "POST"): Promise<T> {
  let response: Response
  try {
    response = await fetch("/api" + path, {
      credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout(
        path.endsWith("/check") ? 40000 : path === "/shopping/search" ? 20000 : 12000),
      ...((payload || method === "DELETE") && {
        method,
        headers: { "Content-Type": "application/json", "X-Watchdog-Request": "1" },
        body: JSON.stringify(payload),
      }),
    })
  } catch {
    throw new ApiError(0, "Couldn’t reach Internet Watchdog. Check your connection and try again.")
  }
  if (response.status === 204) return undefined as T
  const result = await response.json().catch(() => null)
  if (!response.ok || result === null) {
    const message = response.status === 429 && !path.startsWith("/watches/") ? "Too many attempts. Wait a minute and try again."
      : response.status < 500 && typeof result?.detail === "string" ? result.detail
      : "The service is unavailable. Please try again."
    throw new ApiError(response.status, message)
  }
  return result
}
