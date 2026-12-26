import { test, expect } from "@playwright/test"
import { readProduct } from "../../extension/read.mjs"

test("open a price draft without sending a search or creating a monitor",async ({page})=>{
  const link="https://www.amazon.in/dp/B123456789"
  await page.route(/^https:\/\/www\.amazon\.in\//,route=>route.fulfill({contentType:"text/html; charset=utf-8",body:
    '<h1>Headphones</h1><div id="corePrice_feature_div"><div class="priceToPay"><span class="a-offscreen">₹1,099</span></div></div>'}))
  await page.goto(link+"?tag=discard")
  expect(await page.evaluate(readProduct)).toEqual({title:"Headphones",price:1099,link})
  await page.addScriptTag({type:"application/ld+json",content:JSON.stringify({"@type":"Product",offers:{"@type":"Offer",price:2000,priceCurrency:"INR"}})})
  expect((await page.evaluate(readProduct)).price).toBeNull()
  const writes=[]
  await page.route("**/api/**",route=>{
    if(route.request().method()!=="GET") writes.push(route.request().url())
    return route.fulfill({json:route.request().url().endsWith("/auth/me")?{id:"user",email:"reader@example.org"}:[]})
  })
  await page.goto("/#shop?link="+encodeURIComponent(link)+"&budget=900")
  await expect(page.locator("#quick-product")).toHaveValue(link)
  await expect(page.locator("#quick-budget")).toHaveValue("900")
  expect(writes).toEqual([])
})

test("only use single offers on supported product pages",async ({page})=>{
  await page.route(/^https:\/\//,route=>route.fulfill({contentType:"text/html; charset=utf-8",body:
    '<h1>Speaker</h1><script type="application/ld+json">{"@type":"Product","offers":{"@type":"Offer","price":1200,"priceCurrency":"INR"}}</script>'}))
  for (const link of ["https://www.flipkart.com/item/p/itm123?pid=ABCDEF","https://www.croma.com/item/p/123"]) {
    await page.goto(link+"#ignore")
    expect(await page.evaluate(readProduct)).toEqual({title:"Speaker",price:1200,link})
  }
  await page.goto("https://www.amazon.in/s?k=speaker")
  expect(await page.evaluate(readProduct)).toBeNull()
})
