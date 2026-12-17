import { test, expect } from "@playwright/test"

const sources = [
  { id: "page", canonical_url: "https://campus.example/notices", adapter: "html",
    minimum_interval_seconds: 60, condition_kinds: ["keyword_appears", "text_changed"] },
  { id: "feed", canonical_url: "https://campus.example/updates/feed.xml", adapter: "rss",
    minimum_interval_seconds: 900, condition_kinds: ["text_changed"] },
]

async function setup(page, catalogue, saveStatus = 201) {
  const previews = []
  const saves = []
  await page.route("**/api/**", async route => {
    const request = route.request()
    const path = request.url().split("/api/")[1]
    if (request.method() === "POST") {
      expect(request.headers()["x-watchdog-request"]).toBe("1")
      const draft = request.postDataJSON()
      if (path === "watches/preview") {
        previews.push(draft)
        const source = catalogue.find(s => s.id === draft.source_id)
        return route.fulfill({ json: { ...draft, source } })
      }
      expect(path).toBe("watches")
      saves.push(draft)
      return route.fulfill({ status: saveStatus, json: { ...draft, id: "watch", status: "active" } })
    }
    const data = { "auth/me": {id: "user", email: "user@example.org"}, watches: [], sources: catalogue }
    return route.fulfill({ json: data[path] })
  })
  await page.goto("/")
  await page.getByRole("button", {name:"New watch"}).click()
  return {previews, saves}
}

for (const width of [1440, 390]) {
  test("edit preview and confirm a source-specific rule at " + width, async ({page}, info) => {
    await page.setViewportSize({width, height:800})
    const {previews, saves} = await setup(page, sources)
    const dialog = page.getByRole("dialog")
    const button = name => dialog.getByRole("button", {name, exact:true})
    await dialog.getByLabel("Keyword or phrase").fill("   ")
    await button("Preview rule").click()
    await expect(dialog.getByRole("alert")).toContainText("Enter a keyword")
    await dialog.getByLabel("Keyword or phrase").fill("  Results declared  ")
    await dialog.getByLabel("Check every").fill("10")
    await page.screenshot({path:info.outputPath("form.png")})
    await button("Preview rule").click()
    await expect(dialog).toContainText("“Results declared”")
    expect(previews[0].interval_seconds).toBe(600)
    expect(saves).toHaveLength(0)
    await button("Edit rule").click()
    await expect(dialog.getByLabel("Check every")).toHaveValue("10")
    await dialog.getByLabel("Source").selectOption("feed")
    await expect(dialog.getByLabel("Keyword or phrase")).toHaveCount(0)
    await expect(dialog.getByLabel("Check every")).toHaveValue("15")
    await dialog.getByLabel("Alert again on future matches").uncheck()
    await dialog.getByLabel("Check every").fill("14")
    await button("Preview rule").click()
    expect(previews).toHaveLength(1)
    await dialog.getByLabel("Check every").fill("30")
    await button("Preview rule").click()
    await expect(dialog).toContainText("Every 30 minutes")
    await page.screenshot({path:info.outputPath("review.png")})
    await button("Create watch").click()
    await expect(dialog).toHaveCount(0)
    expect(saves).toEqual([previews[1]])
    expect(saves[0]).toEqual({source_id:"feed", interval_seconds:1800,
      condition:{kind:"text_changed"}, alert_policy:{rearm:false, alert_initial:false}})
    await expect(page.getByRole("link")).toHaveAttribute("href",sources[1].canonical_url)
    await expect(page.getByRole("button",{name:/Active 1/})).toBeVisible()
  })
}

test("empty catalogue explains the prerequisite and permits closing", async ({page}) => {
  const {previews, saves} = await setup(page, [])
  await expect(page.getByRole("dialog")).toContainText("No supported sources")
  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  expect([...previews,...saves]).toHaveLength(0)
})

test("uncertain save cannot be resubmitted in the dialog", async ({page}) => {
  const {saves} = await setup(page, sources, 502)
  await page.getByLabel("Alert when").selectOption("text_changed")
  await page.getByRole("button",{name:"Preview rule"}).click()
  await page.getByRole("button",{name:"Create watch"}).click()
  await expect(page.getByRole("alert")).toContainText("refresh your watches")
  await expect(page.getByRole("button",{name:"Create watch"})).toHaveCount(0)
  expect(saves).toHaveLength(1)
})
