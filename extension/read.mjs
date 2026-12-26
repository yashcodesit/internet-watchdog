// Executed in Chrome's isolated world only when the user opens the popup.
export function readProduct() {
  const url = new URL(location.href)
  if (url.protocol !== "https:" || url.username || url.password || url.port) return null
  const host = url.hostname.replace(/^www\./, "")
  const path = url.pathname
  const asin = path.match(/\/(?:dp|gp\/product)\/([A-Z0-9]{10})(?:\/|$)/)?.[1]
  const pid = url.searchParams.get("pid")
  url.search = url.hash = ""
  let selector
  if (host === "amazon.in" && asin) {
    const selected = document.querySelector("#ASIN")?.value || asin
    if (!/^[A-Z0-9]{10}$/.test(selected)) return null
    url.pathname = "/dp/" + selected
    selector = "#corePriceDisplay_desktop_feature_div .priceToPay .a-offscreen, #corePrice_feature_div .priceToPay .a-offscreen"
  } else if (host === "flipkart.com" && /\/p\/itm[a-z0-9]+\/?$/i.test(path)) {
    if (pid && /^[A-Z0-9]{6,32}$/.test(pid)) url.searchParams.set("pid", pid)
    selector = "h1 + div .Nx9bqj, .CEmiEU .Nx9bqj"
  } else if (host === "croma.com" && /\/p\/\d+\/?$/.test(path)) {
    selector = ".pdp-price, #pdp-product-price"
  } else return null

  const title = document.querySelector("#productTitle, h1")?.innerText.trim().slice(0,160)
  if (!title) return null
  const prices = new Set()
  let unavailable = /unavailable|out of stock|sold out/i.test(document.querySelector("#availability, .stock-status")?.innerText || "")
  function add(value) {
    const amount = String(value).replace(/[,\s]/g,"")
    if (/^\d{1,13}(\.\d{1,2})?$/.test(amount) && Number(amount)>0) prices.add(Number(amount))
  }
  for (const node of document.querySelectorAll(selector)) {
    if (node.getClientRects().length && /^₹/.test(node.textContent.trim())) add(node.textContent.trim().slice(1))
  }
  for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
    let product
    try { product = JSON.parse(script.textContent) } catch { continue }
    const offer = product?.offers
    if (product?.["@type"] !== "Product" || offer?.["@type"] !== "Offer" || offer.priceCurrency !== "INR") continue
    if (offer.availability && !/\/InStock$/.test(offer.availability)) unavailable = true
    add(offer.price)
  }
  return {title, link:url.href, price: !unavailable && prices.size === 1 ? [...prices][0] : null}
}
