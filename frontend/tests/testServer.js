import { env } from "node:process"
import { createServer } from "vite"

export function testServer({ isolated = false } = {}) {
  const port = env.WATCHDOG_TEST_API_PORT
  if (isolated && !port) throw new Error("Launch live tests via dashboard_live.py")
  if (port && (!/^[1-9]\d{0,4}$/.test(port) || Number(port) > 65535)) {
    throw new Error("Invalid local test API port")
  }
  return createServer({ server: {
    port: 0, open: false,
    ...(port && { proxy: { "/api": { target: "http://127.0.0.1:" + port } } }),
  } })
}
