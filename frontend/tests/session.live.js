import assert from "node:assert/strict"
import test from "node:test"
import { randomUUID } from "node:crypto"
import { env } from "node:process"
import { setTimeout as wait } from "node:timers/promises"
import { chromium } from "@playwright/test"
import { testServer } from "./testServer.js"

async function inboxMessage(email, subject) {
  const base = "http://127.0.0.1:8025/api/v1/"
  for (let i = 0; i < 80; i++) {
    const {messages} = await (await globalThis.fetch(base + "messages")).json()
    const row = messages.find(m => m.To[0]?.Address === email && m.Subject.includes(subject))
    if (row) return (await globalThis.fetch(base + "message/" + row.ID)).json()
    await wait(250)
  }
  throw new Error("Expected local email did not arrive")
}

// Only launched by backend/tests/dashboard_live.py with a disposable schema.
test("register, restore the session and log out through the actual API", async t => {
  const server = await testServer({isolated:true})
  t.after(() => server.close())
  await server.listen()
  const browser = await chromium.launch({ channel: "chrome" })
  t.after(() => browser.close())
  const page = await browser.newPage()
  page.setDefaultTimeout(20000)
  const email = randomUUID() + "@example.org"
  const password = randomUUID().slice(0, 16)
  const button = name => page.getByRole("button", { name, exact: true })
  async function fill() {
    await page.getByLabel("Email address").fill(email)
    await page.getByLabel("Password", { exact: true }).fill(password)
  }
  await page.goto(server.resolvedUrls.local[0])
  await button("Create account").click()
  await fill()
  await page.getByLabel("Confirm password", { exact: true }).fill(password)
  await button("Create account").click()
  await page.getByText("No watches yet").waitFor()
  await button("New search").click()
  await page.getByLabel("Website URL").fill("https://public.example/admissions")
  await page.getByLabel("Keyword or phrase").fill("Admissions now open")
  await page.getByLabel("I have permission", { exact:false }).check()
  await button("Check now").click()
  await page.getByText("Keyword found", { exact:true }).waitFor()
  await button("Close").click()
  await page.getByText("No watches yet").waitFor()
  if (env.WATCHDOG_TEST_MAILPIT === "1") {
    await button("Notification settings").click()
    await button("Send verification code").click()
    const verification = await inboxMessage(email, "Verify your Internet Watchdog email")
    await page.getByLabel("Verification code").fill(verification.Text.trim().split("\n").at(-1))
    await button("Verify email").click()
    await page.getByText("Email alerts enabled.").waitFor()
    await button("Close settings").click()
  }
  assert.ok((await page.context().cookies()).some(cookie => cookie.name === "watchdog_dev" && cookie.httpOnly))
  await button("New monitor").click()
  await page.getByLabel("Keyword or phrase").fill("  Results declared  ")
  await page.getByLabel("Check every").fill("15")
  await button("Preview rule").click()
  await page.getByRole("heading", { name: "Review watch" }).waitFor()
  assert.deepEqual(await page.evaluate(async () => (await globalThis.fetch("/api/watches")).json()), [])
  await button("Create watch").click()
  await page.getByText("Watch created.", { exact: false }).waitFor()
  await page.getByRole("listitem").getByText("Every 15 minutes").waitFor()
  if (env.WATCHDOG_TEST_MAILPIT === "1") {
    const alert = await inboxMessage(email, "Found")
    assert.match(alert.Text, /Results declared today/)
    assert.ok(alert.Text.includes("https://campus.example/notices"))
    assert.match(alert.Text, /UTC/)
    await button("Alerts inbox").click()
    await page.getByRole("dialog").getByText("Found “Results declared”").waitFor()
    await button("Close alerts").click()
  }
  await page.reload()
  await page.getByTitle(email).waitFor({state:"attached"})
  await page.getByText("Keyword “Results declared”").waitFor()
  await button("Sign out").click()
  await button("Sign in").waitFor()
  assert.equal((await page.context().cookies()).length, 0)
  if (env.WATCHDOG_TEST_MAILPIT === "1") {
    await button("Forgot password?").click()
    await page.getByLabel("Email address").fill(email)
    await button("Send reset code").click()
    const reset = await inboxMessage(email, "Reset your Internet Watchdog password")
    await page.getByLabel("Reset code").fill(reset.Text.split(/\r?\n/)[2])
    const replacement = randomUUID().slice(0, 16)
    await page.getByLabel("Password", {exact:true}).fill(replacement)
    await page.getByLabel("Confirm password", {exact:true}).fill(replacement)
    await button("Reset password").click()
    await page.getByText(/Password changed/).waitFor()
    await inboxMessage(email, "password changed")
    await page.getByLabel("Password", {exact:true}).fill(replacement)
  } else {
    await fill()
  }
  await button("Sign in").click()
  await page.getByText("Keyword “Results declared”").waitFor()
  await button("Details for Keyword “Results declared”").click()
  await page.getByText("Scheduled", { exact: true }).waitFor()
  await button("Pause").click()
  await button("Resume").click()
  await button("Pause").waitFor()
  await button("Close details").click()

  // A second watch shares the source job. Editing and deleting it must leave the first intact.
  await button("New monitor").click()
  await page.getByLabel("Alert when").selectOption("text_changed")
  await button("Preview rule").click()
  await button("Create watch").click()
  await button("Details for Text changes").click()
  await button("Edit").click()
  await page.getByLabel("Alert when").selectOption("keyword_appears")
  await page.getByLabel("Keyword or phrase").fill("Admissions")
  await button("Preview rule").click()
  await button("Save changes").click()
  await page.getByRole("dialog").getByText("Keyword “Admissions”").waitFor()
  await button("Delete").click()
  await button("Confirm deletion").click()
  await page.getByRole("dialog").waitFor({state:"hidden"})
  assert.equal(await page.getByRole("listitem").count(), 1)
  await button("Details for Keyword “Results declared”").waitFor()
})
