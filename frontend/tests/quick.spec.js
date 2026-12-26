import { test, expect } from "@playwright/test"

for (const width of [390,1440]) {
  test("explore a seller's history and create a price drop watch at "+width,async ({page})=>{
    await page.setViewportSize({width,height:820})
    const url="https://www.flipkart.com/samsung-s25-256gb/p/itm123456"
    const amazon="https://www.amazon.in/dp/B123456789?tag=testing"
    await page.route("**/api/**",async route=>{
      const path=route.request().url().split("/api/")[1]
      if(path==="auth/me") return route.fulfill({json:{id:"user",email:"reader@example.org"}})
      if(path==="shopping/search") {
        expect(route.request().postDataJSON()).toEqual({product:"Samsung S25 256GB",currency:"INR",budget:"75000"})
        return route.fulfill({json:{configured:true,stores_total:4,stores_checked:3,
          product_links:[{title:"Samsung S25 128GB",store:"Amazon",url:"https://www.amazon.in/dp/B987654321"}],offers:[
          {url,title:"Samsung S25 256GB",price:"75000",direct:true,store:"Flipkart",in_stock:true,checked_at:"2026-01-01T00:00:00Z",history:[{price:"75000",at:"2026-01-01T00:00:00Z"}]},
          {url:amazon,title:"Samsung S25 256GB",price:"75500",direct:true,store:"Amazon",history:[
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
    await expect(page.getByText("Amazon · Price unavailable")).toBeVisible()
    await expect(page.getByRole("link",{name:/Samsung S25 128GB/})).toHaveAttribute("href","https://www.amazon.in/dp/B987654321")
    await expect(page.locator(".amazon-links button")).toHaveCount(0)
    await expect(page.getByRole("link",{name:"Flipkart"})).toHaveAttribute("href",url)
    await expect(page.getByText(/Listed in stock/)).toBeVisible()
    await click("Refresh prices")
    await expect(page.getByText(/3 of 4 sources/)).toBeVisible()
    const order=page.getByLabel("Order or filter prices")
    await order.selectOption("budget")
    await expect(page.locator(".store-offer")).toHaveCount(1)
    await order.selectOption("lowest")
    await expect(page.locator(".store-offer")).toHaveCount(2)
    await expect(page.getByText(/Above budget by .*500/)).toBeVisible()
    const slider=page.getByRole("slider")
    await slider.press("Home")
    await expect(slider).toHaveAttribute("aria-valuetext",/76,000/)
    expect(await page.getByRole("dialog").evaluate(el=>el.scrollWidth<=el.clientWidth)).toBeTruthy()
    await expect(page.getByRole("link",{name:"Buy",exact:true})).toHaveCount(2)
    await expect(page.locator("article").first().getByRole("button",{name:"Set up watch"})).toHaveCount(0)
    const buy=page.getByRole("link",{name:"Buy",exact:true})
    await expect(buy.first()).toHaveAttribute("href",url)
    await expect(buy.last()).toHaveAttribute("href",amazon)
    await click("Set up watch")
    await expect(page.getByLabel("Website URL")).toHaveValue(amazon)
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
      if (path==="searches/user" || path==="alerts?account=user") return route.fulfill({json:[]})
      const body=request.postDataJSON()
      expect(request.headers()["x-watchdog-request"]).toBe("1")
      if (path==="shopping/search") {
        expect(body.public_only).toBe(true)
        return route.fulfill({json:{configured:true,stores_total:4,stores_checked:2,offers:[]}})
      }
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
    await page.getByLabel("Public pages only").check()
    await click("Find products")
    await expect(page.getByRole("link",{name:"Search Google Shopping"})).toHaveAttribute("href",/Headphones%20under%20INR%20500/)
    await expect(page.getByRole("link",{name:"Search Amazon"})).toHaveAttribute("href","https://www.amazon.in/s?k=Headphones")
    await expect(page.getByRole("link",{name:"Search Flipkart"})).toHaveAttribute("href","https://www.flipkart.com/search?q=Headphones")
    await page.getByLabel("Or compare store links").fill("https://first.example/\nhttps://second.example/\nhttps://blocked.example/\nhttps://www.amazon.in/blocked/dp/B123456789?tag=test")
    await permission.check()
    await click("Compare prices")
    await expect(page.getByText("Unavailable page")).toBeVisible()
    await expect(page.getByRole("link",{name:/View on Amazon/})).toHaveAttribute("href","https://www.amazon.in/dp/B123456789")
    await expect(page.locator("article").first()).toContainText("Within budget")
    await expect(page.locator("article").nth(1)).toContainText("Above budget")
    expect(await page.getByRole("dialog").evaluate(el=>el.scrollWidth<=el.clientWidth)).toBeTruthy()
    await page.screenshot({path:info.outputPath("prices.png")})
    await expect(page.getByRole("link",{name:"Buy",exact:true}).first()).toHaveAttribute("href","https://second.example/")
    await page.getByRole("button",{name:"Set up watch"}).click()
    await expect(page.getByLabel("Website URL")).toHaveValue("https://first.example/")
    await expect(page.getByLabel("Target price")).toHaveValue("500")
    await expect(page.getByLabel("Price comparison")).toHaveValue("lte")
  })
}

test("check a page without a phrase and carry the URL into monitoring",async({page})=>{
  await page.route("**/api/**",route=>{
    const request=route.request()
    const path=request.url().split("/api/")[1]
    if(path==="auth/me") return route.fulfill({json:{id:"reader",email:"reader@example.org"}})
    if(path==="websites/check"){
      expect(request.postDataJSON().condition).toEqual({kind:"text_changed",include_product:true})
      return route.fulfill({json:{url:"https://example.org/",report:{status:"baseline",summary:["Registration open","Link count · 4"]}}})
    }
    return route.fulfill({json:[]})
  })
  await page.goto("/")
  const click=name=>page.getByRole("button",{name,exact:true}).click()
  await click("New search")
  await page.getByLabel("Website URL").fill("https://example.org/")
  await page.getByLabel(/I have permission/).check()
  await click("Check whole page")
  await expect(page.getByText("Link count · 4")).toBeVisible()
  await expect(page.getByText("Keyword not found")).toHaveCount(0)
  await click("Set up watch →")
  await expect(page.getByLabel("Website URL")).toHaveValue("https://example.org/")
  await expect(page.getByLabel("Alert when")).toHaveValue("text_changed")
})

test("separate comparison prices from unpriced direct links",async({page})=>{
  await page.route("**/api/**",route=>{
    const path=route.request().url().split("/api/")[1]
    if(path==="auth/me") return route.fulfill({json:{id:"reader",email:"reader@example.org"}})
    if(path==="shopping/search") return route.fulfill({json:{configured:true,offers:[
      {title:"Galaxy S25",price:"61000",direct:false,store:"Amazon",via:"Smartprix",url:"https://l.smartprix.com/l?k=example",history:[]}
    ],product_links:[{title:"S25 Mint",store:"Amazon",url:"https://www.amazon.in/dp/B123456789"}]}})
    return route.fulfill({json:[]})
  })
  await page.goto("/")
  const click=name=>page.getByRole("button",{name,exact:true}).click()
  await click("New search")
  await click("Product price")
  await page.getByLabel("Product name, model or link").fill("Galaxy S25")
  await page.getByLabel("Maximum price").fill("70000")
  await click("Find products")
  await expect(page.getByText(/Comparison price from Smartprix/)).toBeVisible()
  await expect(page.getByRole("link",{name:"View offer"})).toHaveAttribute("href","https://l.smartprix.com/l?k=example")
  await expect(page.getByRole("link",{name:"S25 Mint"})).toHaveAttribute("href","https://www.amazon.in/dp/B123456789")
  await expect(page.getByRole("link",{name:"Buy",exact:true})).toHaveCount(0)
})
