export type Account = { id: string; email: string }
export type Watch = {
  id: string
  source_id: string
  status: "active" | "paused"
  condition: { kind: string; keyword?: string }
  interval_seconds: number
}
export type Source = { id: string; canonical_url: string }

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, payload?: object): Promise<T> {
  let response: Response
  try {
    response = await fetch("/api" + path, {
      credentials: "same-origin", cache: "no-store", signal: AbortSignal.timeout(12000),
      ...(payload && {
        method: "POST",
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
