import { test, expect } from "@playwright/test"

for (const width of [390,1440]) {
  test("inbox opens the right monitor and remembers read alerts at "+width,async({page})=>{
    await page.setViewportSize({width,height:844})
    const watch={id:"w",source_id:"s",status:"active",interval_seconds:900,condition:{kind:"text_changed"},alert_policy:{rearm:true}}
    const source={id:"s",canonical_url:"https://example.org/",condition_kinds:["text_changed"]}
    const rows=[{id:"e",watch_id:"w",source:source.canonical_url,at:"2026-12-19T10:00:00Z",headline:"Website updated",detail:"Registration is open"}]
    await page.route("**/api/**",route=>{
      const path=route.request().url().split("/api/")[1]
      const data={"auth/me":{id:"owner",email:"owner@example.org"},watches:[watch],sources:[source],"alerts?account=owner":rows,
        "watches/w/details":{watch,source,state:"scheduled",check_count:3}}
      return route.fulfill({json:data[path]??[]})
    })
    await page.goto("/")
    const bell=page.getByRole("button",{name:"Alerts inbox"})
    await expect(bell).toHaveAttribute("title",/1 unread/)
    await bell.click()
    const dialog=page.getByRole("dialog")
    await expect(dialog.getByText("Registration is open")).toBeVisible()
    expect(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBeTruthy()
    await dialog.getByText("Website updated").click()
    await expect(dialog.getByText("Watch details")).toBeVisible()
    await page.reload()
    await bell.click()
    await expect(dialog.getByText("0 unread on this browser")).toBeVisible()
    rows.push({...rows[0],id:"e2",detail:"Second change"})
    await dialog.getByRole("button",{name:"Refresh alerts"}).click()
    await expect(dialog.getByText("1 unread on this browser")).toBeVisible()
    await dialog.getByRole("button",{name:"Mark all read"}).click()
    await expect(dialog.getByText("0 unread on this browser")).toBeVisible()
    await page.keyboard.press("Escape")
    await expect(dialog).toHaveCount(0)
  })
}
