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
