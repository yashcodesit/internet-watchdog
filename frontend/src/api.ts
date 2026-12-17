export type Account = { id: string; email: string }
export type Watch = {
  id: string
  source_id: string
  status: "active" | "paused"
  condition: { kind: string; keyword?: string }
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
  condition: { kind: "keyword_appears"; keyword: string } | { kind: "text_changed" }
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
  last_error: string | null
  next_check_at: string | null
}
export type Item = { title?: string; text?: string; value?: string; currency?: string; in_stock?: boolean }
export type WatchEvent = {
  id: string
  evidence: {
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
  if (condition.kind === "text_changed") return "Text changes"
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
      credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout(12000),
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
    const message = response.status === 429 ? "Too many attempts. Wait a minute and try again."
      : response.status < 500 && typeof result?.detail === "string" ? result.detail
      : "The service is unavailable. Please try again."
    throw new ApiError(response.status, message)
  }
  return result
}
