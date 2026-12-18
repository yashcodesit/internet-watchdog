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
      if (path === "websites/preview") {
        previews.push(draft)
        return route.fulfill({json:draft})
      }
      if (path === "websites") {
        saves.push(draft)
        return route.fulfill({status:201,json:{...draft,id:"watch",source_id:"site",status:"active"}})
      }
      if (path === "watches/preview") {
        previews.push(draft)
        const source = catalogue.find(s => s.id === draft.source_id)
        return route.fulfill({ json: { ...draft, source } })
      }
      expect(path).toBe("watches")
      saves.push(draft)
      return route.fulfill({ status: saveStatus, json: { ...draft, id: "watch", status: "active" } })
    }
    const data = { "auth/me": {id: "user", email: "user@example.org"}, "searches/user":[], watches: [], sources: catalogue }
    return route.fulfill({ json: data[path] })
  })
  await page.goto("/")
  await page.getByRole("button", {name:"New monitor"}).click()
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

test("monitor a URL without a keyword",async ({page})=>{
  const {saves}=await setup(page,[])
  await page.keyboard.press("Escape")
  await page.getByLabel("Monitor a website").fill("https://campus.example/notices")
  await page.getByRole("button",{name:"Monitor changes"}).click()
  await expect(page.getByLabel("Alert when")).toHaveValue("text_changed")
  await expect(page.getByLabel("Keyword or phrase")).toHaveCount(0)
  await page.getByLabel("I have permission").check()
  await page.getByRole("button",{name:"Preview rule"}).click()
  await page.getByRole("button",{name:"Create watch"}).click()
  await expect(page.getByRole("link")).toHaveAttribute("href","https://campus.example/notices")
  expect(saves[0].condition).toEqual({kind:"text_changed",include_product:true})
})

test("empty catalogue offers a custom website and permits closing", async ({page}) => {
  const {previews, saves} = await setup(page, [])
  await expect(page.getByLabel("Website URL")).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  expect([...previews,...saves]).toHaveLength(0)
})

for (const width of [390,1440]) {
  test("custom website and target price at "+width, async ({page},info) => {
    await page.setViewportSize({width,height:800})
    const {previews,saves} = await setup(page,sources)
    await page.getByRole("button",{name:/Enter website URL/}).click()
    const dialog = page.getByRole("dialog")
    const url = "https://shop.example/item"
    await dialog.getByLabel("Website URL").fill(url)
    await dialog.getByLabel("I have permission").check()
    await dialog.getByLabel("Alert when").selectOption("numeric_threshold")
    await dialog.getByLabel("Target price").fill("500")
    await dialog.getByLabel("Only when in stock").check()
    await page.screenshot({path:info.outputPath("custom.png")})
    expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy()
    await dialog.getByRole("button",{name:"Preview rule"}).click()
    await expect(dialog).toContainText("Price below INR 500 and in stock")
    expect(saves).toHaveLength(0)
    await dialog.getByRole("button",{name:"Create watch"}).click()
    await expect(page.getByRole("link")).toHaveAttribute("href",url)
    expect(saves).toEqual(previews)
    expect(saves[0]).toMatchObject({url, authorized:true,interval_seconds:900,
      condition:{kind:"numeric_threshold",threshold:"500",require_in_stock:true}})
  })
}

test("declaration rule stays on approved notice boards", async ({page}) => {
  const {saves} = await setup(page,[{...sources[0],adapter:"official_notice",condition_kinds:["result_declared"]}])
  const dialog = page.getByRole("dialog")
  await expect(dialog.getByLabel("Alert when")).toHaveValue("result_declared")
  await dialog.getByRole("button",{name:"Preview rule"}).click()
  await expect(dialog).toContainText("Exam result declaration published")
  await dialog.getByRole("button",{name:"Create watch"}).click()
  await expect(dialog).toHaveCount(0)
  expect(saves[0].condition).toEqual({kind:"result_declared"})
})

for (const width of [390,1440]) {
  test("filter an admission opening at "+width, async ({page}) => {
    await page.setViewportSize({width,height:800})
    const {saves} = await setup(page,[{...sources[0],adapter:"official_notice",condition_kinds:["result_declared","admission_open"]}])
    const dialog = page.getByRole("dialog")
    await dialog.getByLabel("Alert when").selectOption("admission_open")
    await dialog.getByLabel("Exam or programme").fill("CUET UG")
    await dialog.getByLabel("Year",{exact:true}).fill("2027")
    await dialog.getByLabel("Session",{exact:true}).fill("2")
    expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy()
    await dialog.getByRole("button",{name:"Preview rule"}).click()
    await expect(dialog).toContainText("Admissions or registration open · CUET UG · 2027 · Session 2")
    await dialog.getByRole("button",{name:"Edit rule"}).click()
    await expect(dialog.getByLabel("Exam or programme")).toHaveValue("CUET UG")
    await dialog.getByRole("button",{name:"Preview rule"}).click()
    await dialog.getByRole("button",{name:"Create watch"}).click()
    await expect(dialog).toHaveCount(0)
    expect(saves[0].condition).toEqual({kind:"admission_open",exam:"CUET UG",year:2027,session:2})
  })
}

test("uncertain save cannot be resubmitted in the dialog", async ({page}) => {
  const {saves} = await setup(page, sources, 502)
  await page.getByLabel("Alert when").selectOption("text_changed")
  await page.getByRole("button",{name:"Preview rule"}).click()
  await page.getByRole("button",{name:"Create watch"}).click()
  await expect(page.getByRole("alert")).toContainText("refresh your watches")
  await expect(page.getByRole("button",{name:"Create watch"})).toHaveCount(0)
  expect(saves).toHaveLength(1)
})
