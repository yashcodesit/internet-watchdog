import assert from "node:assert/strict"
import test from "node:test"
import { URL } from "node:url"
import { createServer } from "vite"

test("Vite serves the app and forwards requests to the ready API", async t => {
  const server = await createServer({ server: { port: 0, open: false } })
  t.after(() => server.close())
  await server.listen()
  const base = server.resolvedUrls.local[0]
  const page = await globalThis.fetch(base)
  assert.equal(page.status, 200)
  assert.match(await page.text(), /src\/main\.tsx/)
  const api = await globalThis.fetch(new URL("/api/", base))
  assert.equal(api.status, 200)
  assert.equal((await api.json()).name, "Internet Watchdog")
  const ready = await globalThis.fetch(new URL("/api/health/ready", base))
  assert.equal(ready.status, 200)
  assert.deepEqual(await ready.json(), { status: "ready" })
})
