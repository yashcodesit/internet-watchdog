import { test, expect } from "@playwright/test"

const account = { id: "owner", email: "reader@example.org" }
const watches = [
  { id: "one", source_id: "site", interval_seconds: 60, status: "active", condition: { kind: "keyword_appears", keyword: "Results declared" } },
  { id: "two", source_id: "other", interval_seconds: 900, status: "paused", condition: { kind: "text_changed" } },
]

for (const width of [1440, 390]) {
  test("account lifecycle and watch filters at " + width, async ({page}, info) => {
    await page.setViewportSize({ width, height: 900 })
    let loggedIn = false
    let registered = false
    let rows = []
    await page.route("**/api/**", async route => {
      const request = route.request()
      const path = request.url().split("/api/")[1]
      if (request.method() === "POST") {
        expect(request.headers()["x-watchdog-request"]).toBe("1")
        if (path === "auth/register") registered = true
        if (path === "auth/login") loggedIn = registered
        if (path === "auth/logout") {
          loggedIn = false
          return route.fulfill({ status: 204 })
        }
        return route.fulfill({ json: account })
      }
      if (!loggedIn) return route.fulfill({ status: 401, json: {detail:"Authentication required"} })
      const responses = { "auth/me": account, watches: rows, sources: [{ id:"site", canonical_url:"https://campus.example/notices" }] }
      return route.fulfill({ json: responses[path] })
    })
    await page.goto("/")
    const button = name => page.getByRole("button", {name, exact:true})
    await expect(button("Sign in")).toBeVisible()
    await page.evaluate(() => globalThis.document.fonts.ready)
    await page.screenshot({path:info.outputPath("signin.png")})
    await button("Create account").click()
    await page.getByLabel("Email address").fill(account.email)
    const password = page.getByLabel("Password", {exact:true})
    await password.fill("a test passphrase only")
    await button("Show password").click()
    await expect(password).toHaveAttribute("type","text")
    await button("Create account").click()
    await expect(page.getByText("No watches yet")).toBeVisible()
    rows = watches
    await page.reload()
    await expect(page.getByText("Results declared", {exact:false})).toBeVisible()
    await expect(page.getByText("Source unavailable")).toBeVisible()
    await expect(page.getByRole("link")).toHaveAttribute("href","https://campus.example/notices")
    await expect(page.getByRole("button",{name:"Refresh"})).toBeEnabled()
    await page.screenshot({path:info.outputPath("dashboard.png")})
    expect(await page.evaluate(() => globalThis.document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    await page.getByRole("button",{name:/Paused/}).click()
    await expect(page.getByRole("link")).toHaveCount(0)
    await page.getByRole("searchbox").fill("Results")
    await button("Clear filters").click()
    await expect(page.getByRole("link")).toBeVisible()
    await button("Sign out").click()
    await expect(button("Sign in")).toBeVisible()
    await page.getByLabel("Email address").fill(account.email)
    await password.fill("a test passphrase only")
    await button("Sign in").click()
    await expect(page.getByRole("link")).toBeVisible()
    loggedIn = false
    await button("Refresh").click()
    await expect(page.getByRole("alert")).toContainText("Session expired")
    await expect(page.getByRole("link")).toHaveCount(0)
  })
}
