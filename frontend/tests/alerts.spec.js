import { test, expect } from "@playwright/test"

for (const width of [390,1440]) {
  test("inbox opens the right monitor and remembers read alerts at "+width,async({page})=>{
    await page.setViewportSize({width,height:844})
    const watch={id:"w",source_id:"s",status:"active",interval_seconds:900,condition:{kind:"text_changed"},alert_policy:{rearm:true}}
    const source={id:"s",canonical_url:"https://example.org/",condition_kinds:["text_changed"]}
    const rows=[{id:"e",watch_id:"w",source:source.canonical_url,at:"2026-12-19T10:00:00Z",headline:"Website updated",detail:"Registration is open"}]
    await page.route("**/api/**",route=>{
      const path=route.request().url().split("/api/")[1]
      if (path==="alerts/read") {
        const body=route.request().postDataJSON()
        expect(body.account).toBe("owner")
        rows.forEach(row=>{ if(body.ids.includes(row.id)) row.read=true })
        return route.fulfill({status:204})
      }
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
    await expect.poll(()=>rows[0].read).toBe(true)
    await page.evaluate(()=>globalThis.localStorage.clear())
    await page.reload()
    await bell.click()
    await expect(dialog.getByText("Unread only (0)")).toBeVisible()
    rows.push({...rows[0],read:false,id:"e2",detail:"Second change"})
    await dialog.getByRole("button",{name:"Refresh alerts"}).click()
    await dialog.getByText("Unread only (1)").click()
    await expect(dialog.getByText("Registration is open")).toHaveCount(0)
    await dialog.getByRole("button",{name:"Mark all read"}).click()
    await expect(dialog.getByText("You’re all caught up.")).toBeVisible()
    await expect.poll(()=>rows[1].read).toBe(true)
    await page.keyboard.press("Escape")
    await expect(dialog).toHaveCount(0)
  })
}
