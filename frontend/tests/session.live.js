import assert from "node:assert/strict"
import test from "node:test"
import { randomUUID } from "node:crypto"
import { chromium } from "@playwright/test"
import { createServer } from "vite"

// Only launched by backend/tests/dashboard_live.py with a disposable schema.
test("register, restore the session and log out through the actual API", async t => {
  const server = await createServer({ server: { port: 5173, strictPort: true } })
  t.after(() => server.close())
  await server.listen()
  const browser = await chromium.launch({ channel: "chrome" })
  t.after(() => browser.close())
  const page = await browser.newPage()
  page.setDefaultTimeout(20000)
  const email = randomUUID() + "@example.org"
  const password = randomUUID()
  const button = name => page.getByRole("button", { name, exact: true })
  async function fill() {
    await page.getByLabel("Email address").fill(email)
    await page.getByLabel("Password", { exact: true }).fill(password)
  }
  await page.goto(server.resolvedUrls.local[0])
  await button("Create account").click()
  await fill()
  await button("Create account").click()
  await page.getByText("No watches yet").waitFor()
  assert.ok((await page.context().cookies()).some(cookie => cookie.name === "watchdog_dev" && cookie.httpOnly))
  await button("New watch").click()
  await page.getByLabel("Keyword or phrase").fill("  Results declared  ")
  await page.getByLabel("Check every").fill("15")
  await button("Preview rule").click()
  await page.getByRole("heading", { name: "Review watch" }).waitFor()
  assert.deepEqual(await page.evaluate(async () => (await globalThis.fetch("/api/watches")).json()), [])
  await button("Create watch").click()
  await page.getByText("Watch created.", { exact: false }).waitFor()
  await page.getByRole("listitem").getByText("Every 15 minutes").waitFor()
  await page.reload()
  await page.getByText(email).waitFor()
  await page.getByText("Keyword “Results declared”").waitFor()
  await button("Sign out").click()
  await button("Sign in").waitFor()
  assert.equal((await page.context().cookies()).length, 0)
  await fill()
  await button("Sign in").click()
  await page.getByText("Keyword “Results declared”").waitFor()
})
