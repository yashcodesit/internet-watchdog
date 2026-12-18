import { test, expect } from "@playwright/test"

async function imageSearch(page) {
  await page.route("**/api/**", route => route.fulfill({json:route.request().url().endsWith("/auth/me")
    ? {id:"user",email:"reader@example.org"} : []}))
  await page.goto("/")
  await page.getByRole("button",{name:"Quick check"}).click()
  await page.getByRole("button",{name:"Image",exact:true}).click()
  return page.getByLabel("Image description or public image URL")
}

for (const width of [390,1440]) {
  test("image search and product handoff at "+width,async ({page})=>{
    await page.setViewportSize({width,height:820})
    const file = {
      title:"File:Snow leopard.jpg", index:1,
      imageinfo:[{mime:"image/jpeg",thumburl:"https://thumb.wikimedia.org/example.jpg",
        url:"https://upload.wikimedia.org/example.jpg",descriptionurl:"https://commons.wikimedia.org/wiki/File:Snow_leopard.jpg"}],
    }
    await page.route("https://thumb.wikimedia.org/**", route=>route.fulfill({contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'}))
    await page.route("https://commons.wikimedia.org/w/api.php**",route=>{
      const term = new globalThis.URL(route.request().url()).searchParams.get("gsrsearch")
      if(term==="offline") return route.abort()
      return route.fulfill({headers:{"access-control-allow-origin":"*"},json:{query:{pages:term==="snow leopard" ? [
        file, {...file,title:"Bad source",imageinfo:[{...file.imageinfo[0],thumburl:"https://other.example/banner.jpg"}]},
      ]:[]}}})
    })
    const input = await imageSearch(page)
    const find = page.getByRole("button",{name:"Find images"})
    await input.fill("snow leopard")
    await find.click()
    await expect(page.getByText("1 image from Wikimedia Commons")).toBeVisible()
    await expect(page.locator(".image-grid img")).toBeVisible()
    await expect(page.getByText("Bad source")).toHaveCount(0)
    await expect(page.getByText("Similar on Lens")).toHaveAttribute("href",/url=https%3A%2F%2Fupload.wikimedia.org/)
    expect(await page.getByRole("dialog").evaluate(el=>el.scrollWidth<=el.clientWidth)).toBeTruthy()
    await page.getByText("Check product prices").click()
    await expect(page.getByLabel("Product name, model or link")).toHaveValue("snow leopard")
    await page.getByRole("button",{name:"Image",exact:true}).click()
    await input.fill("nothing")
    await find.click()
    await expect(page.getByText(/No matching images/)).toBeVisible()
    await input.fill("offline")
    await find.click()
    await expect(page.getByRole("alert")).toContainText("Couldn’t reach")
    for(const url of ["http://example.org/a.jpg","https://localhost/a","https://example.org/p?token=x","https://name:pass@example.org/a.jpg","javascript:alert(1)"]) {
      await input.fill(url)
      await expect(page.getByRole("alert")).toContainText("public HTTPS")
      await expect(page.getByText("Find similar images")).toHaveCount(0)
    }
    await input.fill("https://example.org/a.jpg")
    await expect(page.getByText("Find similar images")).toHaveAttribute("href","https://lens.google.com/uploadbyurl?url=https%3A%2F%2Fexample.org%2Fa.jpg")
    await expect(page.getByText("Use a photo from your device")).toHaveAttribute("href","https://images.google.com/")
  })
}

test("live Commons thumbnails",async ({page})=>{
  test.skip(!globalThis.process.env.TEST_COMMONS,"Opt in to a public Wikimedia query")
  const input = await imageSearch(page)
  await input.fill("snow leopard")
  await page.getByRole("button",{name:"Find images"}).click()
  await expect.poll(()=>page.locator(".image-grid img").evaluateAll(images=>images.filter(img=>img.naturalWidth>0).length),
    {timeout:22000}).toBeGreaterThan(0)
})
