import { expect, test } from "@playwright/test"

const source = {
  id: "site", canonical_url: "https://campus.example/notices", adapter: "html",
  condition_kinds: ["keyword_appears", "text_changed"], minimum_interval_seconds: 60,
}
const initial = {
  id: "one", source_id: source.id, status: "active", interval_seconds: 90,
  condition: {kind:"keyword_appears",keyword:"Admissions"},
  alert_policy:{ alert_initial:false, rearm:false },
}
const events = Array.from({length:6}, (_, i) => ({
  id: String(i), evidence: {
    source_url:source.canonical_url, condition:{kind:"text_changed"},
    changes:["Updated · Registration closed → Registration open " + i,"Added · Enrolment notice"],
    observed_at:"2026-12-17T10:01:00Z", previous_at:"2026-12-17T10:00:00Z",
    before:{text:"Registration closed"}, after:{text:"Registration open " + i},
  },
}))

async function openPanel(page, unavailable = false, report = null) {
  let watch = report ? {...initial,condition:{kind:"text_changed",include_product:true},stats:{count:17,checked_at:"2026-12-17T10:01:00Z",comparison:report.status}} : initial
  const writes = []
  await page.route("**/api/**", async route => {
    const request = route.request()
    const path = request.url().split("/api/")[1]
    if (request.method() !== "GET") {
      expect(request.headers()["x-watchdog-request"]).toBe("1")
      if (path === "watches/one/check") {
        expect(request.method()).toBe("POST")
        return route.fulfill({json:{message:"Keyword found",checked_at:"2026-12-17T10:02:00Z"}})
      }
      if (path === "watches/preview") return route.fulfill({json:{ ...request.postDataJSON(),source }})
      expect(path).toBe("watches/one")
      writes.push(request.method())
      if (request.method() === "DELETE") return route.fulfill({status:204})
      const patch = request.postDataJSON()
      expect(patch.source_id).toBeUndefined()
      watch = {...watch,...patch}
      return route.fulfill({json:watch})
    }
    if (path.startsWith("watches/one/events?")) {
      const offset = Number(new globalThis.URL(request.url()).searchParams.get("offset"))
      return route.fulfill({json:events.slice(offset)})
    }
    const paused = watch.status === "paused"
    const responses = {
      "searches/user":[],
      "auth/me":{id:"user",email:"user@example.org"}, sources:unavailable ? [] : [source], watches:[watch],
      "watches/one/details":{
        watch, source:unavailable ? null : source, state:paused ? "paused" : unavailable ? "unavailable" : "scheduled",
        latest_report:report, check_count:17, last_check_at:"2026-12-17T10:01:00Z", next_check_at:paused || unavailable ? null : "2026-12-17T10:02:30Z",
      },
    }
    return route.fulfill({json:responses[path]})
  })
  await page.goto("/")
  await page.getByRole("button",{name:/Details for/}).click()
  return writes
}

test("show the latest comparison even when no alert fired",async ({page})=>{
  await page.setViewportSize({width:390,height:850})
  await openPanel(page,false,{status:"unchanged",summary:["Admissions","Link count · 2"],changes:[],previous_at:"2026-12-17T10:00:00Z"})
  const panel=page.getByRole("dialog")
  await expect(panel.getByRole("heading",{name:"No changes"})).toBeVisible()
  await expect(panel.getByText(/Compared with the scheduled reading/)).toBeVisible()
  await expect(panel.getByText("Link count · 2")).toBeVisible()
  await expect(page.locator(".monitor-reading")).toContainText("No changes")
})

for (const width of [1440,390]) {
  test("history and controls at " + width, async ({page},info) => {
    await page.setViewportSize({width,height:900})
    const writes = await openPanel(page)
    const panel = page.getByRole("dialog",{name:"Watch details"})
    await expect(panel.getByText("Total checks").locator("+ dd")).toHaveText("17")
    const click = name => page.getByRole("button",{name,exact:true}).click()
    await click("Check now")
    await expect(panel.getByRole("status").getByText("Keyword found")).toBeVisible()
    await expect(panel.getByText("Total checks").locator("+ dd")).toHaveText("17")
    await expect(panel.locator("time").first()).toHaveAttribute("datetime","2026-12-17T10:01:00Z")
    await expect(panel.locator("time").nth(1)).toHaveAttribute("datetime","2026-12-17T10:02:30Z")
    await expect(panel.locator(".history summary").first()).toContainText("Updated · Registration closed → Registration open 0")
    await panel.locator(".history summary").first().click()
    await expect(panel.getByText("Added · Enrolment notice").first()).toBeVisible()
    await expect(panel.getByText("Registration closed",{exact:false}).first()).toBeVisible()
    await expect(panel.locator(".history p").filter({hasText:"Registration open 0"})).toBeVisible()
    await page.screenshot({path:info.outputPath("details.png")})
    expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy()
    await click("Older")
    await expect(panel.locator(".history summary")).toHaveCount(1)
    await click("Newer")
    await expect(panel.locator(".history summary")).toHaveCount(5)
    await click("Pause")
    await expect(panel.getByText("Not scheduled")).toBeVisible()
    await click("Resume")
    await click("Edit")
    await expect(page.getByLabel("Check every")).toHaveValue("90")
    await expect(page.getByLabel("Source",{exact:true})).toBeDisabled()
    await expect(page.getByLabel("Alert again on future matches")).not.toBeChecked()
    await page.getByLabel("Keyword or phrase").fill("Exam dates")
    await click("Preview rule")
    await click("Save changes")
    await expect(panel).toContainText("Exam dates")
    await click("Delete")
    await click("Cancel")
    expect(writes).toEqual(["PATCH","PATCH","PATCH"])
    await click("Delete")
    await click("Confirm deletion")
    await expect(page.getByText("No watches yet")).toBeVisible()
    expect(writes.at(-1)).toBe("DELETE")
  })
}

test("countdown and temporary manual history across visits", async ({page}) => {
  await page.clock.install({time:new Date("2026-12-17T10:01:00Z")})
  await page.clock.pauseAt(new Date("2026-12-17T10:01:30Z"))
  await openPanel(page)
  const timer = page.getByRole("timer")
  await expect(timer).toHaveText("1m 0s left")
  await page.clock.fastForward(2000)
  await expect(timer).toHaveText("58s left")
  await page.clock.resume()
  const click = name => page.getByRole("button",{name,exact:true}).click()
  for (let n=1; n<=6; n++) {
    await click("Check now")
    await expect(page.getByText("Manual checks this session (" + Math.min(n,5) + ")")).toBeVisible()
  }
  await click("Close details")
  await page.getByRole("button",{name:/Details for/}).click()
  await page.getByText("Manual checks this session (5)").click()
  await expect(page.locator(".recent-checks strong")).toHaveCount(5)
  await click("Clear manual history")
  await expect(page.getByText("Keyword found")).toHaveCount(0)
  await click("Pause")
  await expect(timer).toHaveCount(0)
})

test("unavailable sources can be paused but not resumed or edited",async ({page}) => {
  await openPanel(page,true)
  await expect(page.getByRole("button",{name:"Check now"})).toBeDisabled()
  await expect(page.getByRole("button",{name:"Edit",exact:true})).toBeDisabled()
  await page.getByRole("button",{name:"Pause",exact:true}).click()
  await expect(page.getByRole("button",{name:"Resume"})).toBeDisabled()
})
