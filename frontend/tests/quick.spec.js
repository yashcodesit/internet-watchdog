import { test, expect } from "@playwright/test"

for (const width of [390,1440]) {
  test("explore a seller's history and create a price drop watch at "+width,async ({page})=>{
    await page.setViewportSize({width,height:820})
    const url="https://phones.example/s25"
    await page.route("**/api/**",async route=>{
      const path=route.request().url().split("/api/")[1]
      if(path==="auth/me") return route.fulfill({json:{id:"user",email:"reader@example.org"}})
      if(path==="shopping/search") {
        expect(route.request().postDataJSON()).toEqual({product:"Samsung S25 256GB",currency:"INR",budget:"75000"})
        return route.fulfill({json:{configured:true,offers:[
          {url,title:"Samsung S25 256GB",price:"75000",direct:true,store:"Exact",history:[{price:"75000",at:"2026-01-01T00:00:00Z"}]},
          {url,title:"Samsung S25 256GB",price:"75500",direct:true,store:"Phone Shop",history:[
            {price:"76000",at:"2026-01-01T00:00:00Z"},{price:"75500",at:"2026-01-02T00:00:00Z"}]},
        ]}})
      }
      return route.fulfill({json:[]})
    })
    await page.goto("/")
    const click=name=>page.getByRole("button",{name,exact:true}).click()
    await click("New search")
    await click("Product price")
    await page.getByLabel("Product name, model or link").fill("Samsung S25 256GB")
    await page.getByLabel("Maximum price").fill("75000")
    await click("Find products")
    await expect(page.getByText("Exact price")).toBeVisible()
    await expect(page.getByText(/Above budget by .*500/)).toBeVisible()
    const slider=page.getByRole("slider")
    await slider.press("Home")
    await expect(slider).toHaveAttribute("aria-valuetext",/76,000/)
    expect(await page.getByRole("dialog").evaluate(el=>el.scrollWidth<=el.clientWidth)).toBeTruthy()
    await click("Watch for a price drop →")
    await expect(page.getByLabel("Website URL")).toHaveValue(url)
    await expect(page.getByLabel("Target price")).toHaveValue("75000")
    await expect(page.getByLabel("Price comparison")).toHaveValue("lte")
    await expect(page.getByLabel("I have permission",{exact:false})).not.toBeChecked()
  })
  test("instant keyword check, shopping fallback and store comparison at "+width,async ({page},info) => {
    await page.setViewportSize({width,height:820})
    await page.route("**/api/**",async route => {
      const request = route.request()
      const path = request.url().split("/api/")[1]
      if (path==="auth/me") return route.fulfill({json:{id:"user",email:"reader@example.org"}})
      if (path==="sources" || path==="watches") return route.fulfill({json:[]})
      if (path==="searches/user") return route.fulfill({json:[]})
      const body=request.postDataJSON()
      expect(request.headers()["x-watchdog-request"]).toBe("1")
      if (path==="shopping/search") return route.fulfill({json:{configured:false,offers:[]}})
      expect(path).toBe("websites/check")
      expect(body.authorized).toBe(true)
      if (body.condition.kind==="keyword_appears") return route.fulfill({json:{url:body.url,matched:true}})
      if (body.url.includes("blocked")) return route.fulfill({status:422,json:{detail:"Unavailable page"}})
      const cheap=body.url.includes("second")
      return route.fulfill({json:{url:body.url,title:cheap?"Second shop":"First shop",matched:cheap,price:cheap?"450":"550",in_stock:true}})
    })
    await page.goto("/")
    const click=name=>page.getByRole("button",{name,exact:true}).click()
    await click("New search")
    const permission=page.getByLabel("I have permission",{exact:false})
    await page.getByLabel("Website URL").fill("https://college.example/")
    await page.getByLabel("Keyword or phrase").fill("admissions")
    await permission.check()
    await click("Check now")
    await expect(page.getByText("Keyword found")).toBeVisible()
    await click("Set up watch →")
    await expect(page.getByLabel("Keyword or phrase")).toHaveValue("admissions")
    await click("Cancel")
    await click("New search")
    await click("Product price")
    await page.getByLabel("Product name, model or link").fill("Headphones")
    await page.getByLabel("Maximum price").fill("500")
    await click("Find products")
    await expect(page.getByRole("link",{name:"Search Google Shopping"})).toHaveAttribute("href",/Headphones%20under%20INR%20500/)
    await page.getByLabel("Or compare store links").fill("https://first.example/\nhttps://second.example/\nhttps://blocked.example/")
    await permission.check()
    await click("Compare prices")
    await expect(page.getByText("Unavailable page")).toBeVisible()
    await expect(page.locator("article").first()).toContainText("Within budget")
    await expect(page.locator("article").nth(1)).toContainText("Above budget")
    expect(await page.getByRole("dialog").evaluate(el=>el.scrollWidth<=el.clientWidth)).toBeTruthy()
    await page.screenshot({path:info.outputPath("prices.png")})
    await page.getByRole("button",{name:"Set up watch"}).first().click()
    await expect(page.getByLabel("Website URL")).toHaveValue("https://second.example/")
    await expect(page.getByLabel("Target price")).toHaveValue("500")
    await expect(page.getByLabel("Price comparison")).toHaveValue("lte")
  })
}
