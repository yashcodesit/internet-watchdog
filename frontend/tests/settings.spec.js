import { test, expect } from "@playwright/test"

const account = {id:"user", email:"owner@example.org"}
async function setup(page, availability = {email:true, telegram:true}) {
  let channels = []
  const starts = []
  await page.route("**/api/**", async route => {
    const req = route.request()
    const path = req.url().split("/api/")[1]
    if (req.method() === "GET") {
      const data = {"auth/me":account, "searches/user":[], watches:[], sources:[], channels, "channels/availability":availability}
      return route.fulfill({json:data[path]})
    }
    expect(req.headers()["x-watchdog-request"]).toBe("1")
    if (req.method() === "DELETE") {
      channels = channels.filter(c => path !== "channels/" + c.id)
      return route.fulfill({status:204})
    }
    const body = req.postDataJSON()
    if (req.method() === "PATCH") {
      const row = channels.find(c => path === "channels/" + c.id)
      row.enabled = body.enabled
      return route.fulfill({json:row})
    }
    const kind = body.channel_type
    if (path === "channels") {
      starts.push(kind)
      expect(body).toEqual({channel_type:kind})
      return route.fulfill({status:202,json:{start_url:kind === "email" ? null : "https://t.me/TestBot?start=example",expires_in:600}})
    }
    expect(path).toBe("channels/verify")
    if (body.code !== "valid") return route.fulfill({status:400,json:{detail:"Invalid or expired verification code"}})
    const row = {id:kind,channel_type:kind,destination:kind === "email" ? account.email : "123",
      enabled:true,verified_at:"2026-12-17T10:00:00Z"}
    channels.push(row)
    return route.fulfill({json:row})
  })
  await page.goto("/")
  await page.getByRole("button",{name:"Notification settings"}).click()
  return starts
}

for (const width of [1440,390]) {
  test("email first and independent optional Telegram at " + width, async ({page},info) => {
    await page.setViewportSize({width,height:820})
    const starts = await setup(page)
    const panel = page.getByRole("dialog")
    const click = name => panel.getByRole("button",{name,exact:true}).click()
    await expect(panel.getByText("Primary")).toBeVisible()
    await expect(panel.getByText(account.email)).toBeVisible()
    await expect(panel.getByText("Connect Telegram")).toHaveCount(0)
    await page.screenshot({path:info.outputPath("settings.png")})
    await click("Send verification code")
    const code = panel.getByLabel("Verification code")
    await code.fill("wrong")
    await click("Verify email")
    await expect(panel.getByRole("alert")).toContainText("incorrect")
    await click("Resend code")
    await expect(code).toHaveValue("")
    await code.fill(" valid ")
    await click("Verify email")
    const email = panel.getByRole("switch",{name:"Email alerts"})
    await expect(email).toBeChecked()
    expect(starts).toEqual(["email","email"])
    await email.click()
    await expect(email).not.toBeChecked()
    await email.click()
    await expect(email).toBeChecked()
    await panel.getByRole("button",{name:/Telegram/}).click()
    await click("Connect Telegram")
    await expect(panel.getByRole("link")).toHaveAttribute("href","https://t.me/TestBot?start=example")
    await code.fill("valid")
    await click("Verify Telegram")
    await expect(panel.getByRole("switch")).toHaveCount(2)
    await expect(email).toBeChecked()
    expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy()
    await page.screenshot({path:info.outputPath("linked.png")})
    await panel.getByRole("button",{name:"Disconnect",exact:true}).last().click()
    await click("Cancel")
    await panel.getByRole("button",{name:"Disconnect",exact:true}).last().click()
    await click("Confirm disconnect")
    await expect(panel.getByRole("switch")).toHaveCount(1)
    await expect(email).toBeChecked()
    await click("Close settings")
    await page.getByRole("button",{name:"Notification settings"}).click()
    await expect(email).toBeChecked()
  })
}

test("unconfigured providers explain setup without sending", async ({page}) => {
  const starts = await setup(page,{email:false, telegram:false})
  await expect(page.getByText(/Your alerts are saved/)).toBeVisible()
  await page.getByRole("button",{name:/Telegram/}).click()
  await expect(page.getByText(/Telegram isn’t configured/)).toBeVisible()
  await expect(page.getByText("Send verification code")).toHaveCount(0)
  expect(starts).toHaveLength(0)
})
