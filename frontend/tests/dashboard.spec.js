import { test, expect } from "@playwright/test"

const account = { id: "owner", email: "reader@example.org" }

test("recovery explains unavailable email before collecting an address",async({page})=>{
  await page.route("**/api/**",route=>route.request().url().endsWith("/auth/recovery")
    ? route.fulfill({json:{enabled:false}})
    : route.fulfill({status:401,json:{detail:"Sign in"}}))
  await page.goto("/#login")
  await page.getByRole("button",{name:"Forgot password?"}).click()
  await expect(page.getByText(/Email recovery isn’t available/)).toBeVisible()
  await expect(page.getByLabel("Email address")).toHaveCount(0)
  await page.getByRole("button",{name:"Sign in"}).click()
  await expect(page.getByLabel("Email address")).toBeVisible()
})

test("scheduled check counts update without reloading the dashboard",async({page})=>{
  await page.clock.install()
  await page.route("**/api/**",route=>{
    const path=route.request().url().split("/api/")[1]
    const watch={...watches[0],created_at:"2026-12-29T08:00:00Z"}
    const data={"auth/me":account,watches:[watch],"watches?account=owner":[{...watch,stats:{count:2,checked_at:"2026-12-29T08:15:00Z"}}]}
    return route.fulfill({json:data[path]??[]})
  })
  await page.goto("/")
  await expect(page.getByText("Waiting for first check")).toBeVisible()
  await page.clock.fastForward(61000)
  await expect(page.getByText(/2 checks/)).toBeVisible()
})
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
        if (path === "auth/register") {
          expect(request.postDataJSON()).toEqual({email:account.email, password:newPassword})
          registered = true
        }
        if (path === "auth/login") loggedIn = registered
        if (path === "auth/logout") {
          loggedIn = false
          return route.fulfill({ status: 204 })
        }
        return route.fulfill({ json: account })
      }
      if (!loggedIn) return route.fulfill({ status: 401, json: {detail:"Authentication required"} })
      const responses = { "auth/me": account, "searches/owner":[], watches: rows, sources: [{ id:"site", canonical_url:"https://campus.example/notices" }] }
      return route.fulfill({ json: responses[path] })
    })
    await page.goto("/")
    const button = name => page.getByRole("button", {name, exact:true})
    const newPassword = "x".repeat(width === 390 ? 8 : 20)
    const confirmation = page.getByLabel("Confirm password", {exact:true})
    await expect(button("Sign in")).toBeVisible()
    await page.screenshot({path:info.outputPath("landing.png")})
    await button("Stock").click()
    await expect(page.getByText("Available to order again")).toBeVisible()
    await button("Get started").click()
    await expect(confirmation).toHaveCount(0)
    await page.evaluate(() => globalThis.document.fonts.ready)
    await page.screenshot({path:info.outputPath("signin.png")})
    await button("Create account").click()
    await page.getByLabel("Email address").fill(account.email)
    const password = page.getByLabel("Password", {exact:true})
    for (const length of [7, 21]) {
      await password.fill("x".repeat(length))
      await confirmation.fill("x".repeat(length))
      await button("Create account").click()
      await expect(page.getByRole("alert")).toContainText("8 to 20")
    }
    await password.fill(newPassword)
    await confirmation.fill("different")
    await button("Create account").click()
    await expect(page.getByRole("alert")).toContainText("don’t match")
    await expect(confirmation).toBeFocused()
    expect(registered).toBe(false)
    await confirmation.fill(newPassword)
    await page.screenshot({path:info.outputPath("register.png")})
    await button("Show password").click()
    await expect(password).toHaveAttribute("type","text")
    await expect(confirmation).toHaveAttribute("type","password")
    await button("Create account").click()
    await expect(page.getByText("No watches yet")).toBeVisible()
    rows = [...watches].reverse()
    await page.reload()
    await expect(page.getByText("Results declared", {exact:false})).toBeVisible()
    await expect(page.getByText("Source unavailable")).toBeVisible()
    await expect(page.getByRole("link")).toHaveAttribute("href","https://campus.example/notices")
    await expect(page.getByRole("button",{name:"Refresh"})).toBeEnabled()
    await page.screenshot({path:info.outputPath("dashboard.png")})
    expect(await page.evaluate(() => globalThis.document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    const first = page.getByRole("listitem").first()
    await button("Pin Keyword “Results declared”").click()
    await expect(first).toContainText("Results declared")
    await page.reload()
    await expect(first).toContainText("Results declared")
    await button("Unpin Keyword “Results declared”").click()
    await expect(first).toContainText("Text changes")
    await page.getByLabel("Sort watches").selectOption("interval")
    await expect(first).toContainText("Results declared")
    await page.getByRole("button",{name:/Paused/}).click()
    await expect(page.getByRole("link")).toHaveCount(0)
    await page.getByRole("searchbox").fill("Results")
    await button("Clear filters").click()
    await expect(page.getByRole("link")).toBeVisible()
    await button("Sign out").click()
    await expect(button("Sign in")).toBeVisible()
    await page.getByLabel("Email address").fill(account.email)
    await expect(confirmation).toHaveCount(0)
    await password.fill(newPassword)
    await button("Sign in").click()
    await expect(page.getByRole("link")).toBeVisible()
    loggedIn = false
    await button("Refresh").click()
    await expect(page.getByRole("alert")).toContainText("Session expired")
    await expect(page.getByRole("link")).toHaveCount(0)
  })
}
