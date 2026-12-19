import { test, expect } from "@playwright/test"

test.describe("Public HTML", () => {
  test.use({ javaScriptEnabled: false })
  test("homepage is readable without JavaScript", async ({ page, request }) => {
    await page.goto("/")
    await expect(page.locator("h1")).toHaveCount(1)
    await expect(page.getByRole("heading", { name: "Website monitoring" })).toBeVisible()
    await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", "https://internet-watchdog.vercel.app/")
    await expect(page).toHaveTitle(/Website Change Monitor/)
    await page.locator("summary").first().click()
    await expect(page.locator("details[open] p")).toBeVisible()
    expect(await (await request.get("/robots.txt")).text()).toContain("Sitemap:")
    expect(await (await request.get("/sitemap.xml")).text()).toContain("<loc>https://internet-watchdog.vercel.app/</loc>")
  })
})

test("section links stay on the landing page", async ({page}) => {
  await page.route("**/api/auth/me", route => route.fulfill({status:401, json:{detail:"Sign in"}}))
  await page.goto("/")
  await page.getByRole("link", {name:"FAQ"}).click()
  await expect(page.locator("#faq")).toBeInViewport()
  await page.getByRole("link", {name:"Internet Watchdog"}).last().click()
  await expect(page.locator("h1")).toBeInViewport()
})

test("signed-in users stay in the app until logout, including across tabs", async ({context,page}) => {
  let loggedIn = false
  const account = {id:"owner",email:"owner@example.org"}
  await context.route("**/api/**", route => {
    const path = route.request().url().split("/api/")[1]
    if (path === "auth/login") loggedIn = true
    if (path === "auth/logout") {
      loggedIn = false
      return route.fulfill({status:204})
    }
    if (!loggedIn) return route.fulfill({status:401,json:{detail:"Sign in"}})
    return route.fulfill({json:path.startsWith("auth/") ? account : []})
  })
  const second = await context.newPage()
  await second.goto("/#faq")
  await expect(second.locator("#faq")).toBeVisible()
  await page.goto("/")
  await page.getByRole("button",{name:"Sign in",exact:true}).click()
  await page.getByLabel("Email address").fill(account.email)
  await page.getByLabel("Password",{exact:true}).fill("test-password")
  await page.getByRole("button",{name:"Sign in",exact:true}).click()
  const dashboard = async tab => {
    await expect(tab).toHaveURL(/\/#dashboard$/)
    await expect(tab.getByRole("button",{name:"Sign out"})).toBeVisible()
    await expect(tab.locator(".shore")).toHaveCount(0)
  }
  await dashboard(page)
  await dashboard(second)
  await page.goBack()
  await dashboard(page)
  for (const hash of ["home","how","faq","features","login","register",""]) {
    await page.goto("/#" + hash)
    await dashboard(page)
  }
  await page.getByRole("button",{name:"Internet Watchdog home"}).click()
  await dashboard(page)
  await page.goto("/app.html#home")
  await dashboard(page)
  await page.reload()
  await dashboard(page)
  await page.getByRole("button",{name:"Sign out"}).click()
  await expect(page.getByLabel("Email address")).toBeVisible()
  await page.getByRole("button",{name:"Back home"}).click()
  await expect(page.locator(".shore")).toBeVisible()
  await expect(second.getByLabel("Email address")).toBeVisible()
})

test("unverified sessions never see the guest preview", async ({page}) => {
  let failed = true
  await page.route("**/api/auth/me",route=>route.fulfill({status:failed?503:401,json:{detail:"Unavailable"}}))
  await page.goto("/#home")
  await expect(page.getByRole("alert")).toBeVisible()
  await expect(page.locator(".shore")).toHaveCount(0)
  failed = false
  await page.getByRole("button",{name:"Try again"}).click()
  await expect(page.locator(".shore")).toBeVisible()
})
