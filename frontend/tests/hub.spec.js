import {expect,test} from "@playwright/test"

for(const width of [390,1440]) {
  test("search shortcuts, visual shopping and account history at "+width,async({page},info)=>{
    await page.setViewportSize({width,height:970})
    let records=[]
    const created_at="2026-12-18T10:00:00Z"
    const source={id:"site",canonical_url:"https://campus.example/updates"}
    const watch={id:"one",status:"active",created_at,interval_seconds:3600,source_id:"site",condition:{kind:"text_changed",include_product:true}}
    await page.route("**/api/**",route=>{
      const req=route.request()
      const path=req.url().split("/api/")[1]
      if(path.startsWith("searches/")) {
        if(req.method()==="POST") records.unshift({id:"latest",at:created_at,...req.postDataJSON()})
        if(req.method()==="DELETE") records=[]
        return route.fulfill({json:records})
      }
      const data={"auth/me":{id:"user",email:"reader@example.org"},sources:[source],watches:[watch],"shopping/search":{configured:true,stores_checked:4,stores_total:4,offers:[]}}
      return route.fulfill({json:data[path]})
    })
    await page.goto("/")
    const button=name=>page.getByRole("button",{name})
    await button(/^Website Check/).click()
    await expect(page.getByLabel("Website URL")).toBeVisible()
    await button("Close").click()
    await button(/^Image search/).click()
    await expect(page.getByLabel("Image description")).toBeVisible()
    await button("Close").click()
    await button(/^Shop by image/).click()
    await page.getByLabel("Public image URL (optional)").fill("https://shop.example/photo.jpg")
    await expect(page.getByRole("link",{name:/Shop this image/})).toHaveAttribute("href",/^https:\/\/lens.google.com\/uploadbyurl/)
    await page.getByLabel("Product name or store link").fill("Galaxy S25")
    await button("Continue to price search").click()
    await expect(page.getByLabel("Product name, model or link")).toHaveValue("Galaxy S25")
    await page.getByLabel("Maximum price").fill("75000")
    await button(/^Find products$/).click()
    await expect(page.getByText(/No matching in-stock listings/)).toBeVisible()
    await button("Close").click()
    await expect(button(/^Galaxy S25/)).toBeVisible()
    await page.reload()
    await expect(button(/^Galaxy S25/)).toBeVisible()
    await expect(page.getByText(/Created Dec/)).toBeVisible()
    await page.screenshot({path:info.outputPath("hub.png"),fullPage:true})
    expect(await page.evaluate(()=>globalThis.document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    await button(/^Galaxy S25/).click()
    await expect(page.getByLabel("Maximum price")).toHaveValue("75000")
    await button("Close").click()
    await button("Remove search").click()
    await expect(page.getByText("No searches yet")).toBeVisible()
    await expect(page.getByText("Website updates")).toBeVisible()
  })
}
