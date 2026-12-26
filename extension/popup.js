import { readProduct } from "./read.mjs"

const heading = document.querySelector("h1")
const form = document.querySelector("form")
try {
  const [tab] = await chrome.tabs.query({active:true, currentWindow:true})
  if (!/^https:\/\/(www\.)?(amazon\.in|flipkart\.com|croma\.com)\//.test(tab.url)) throw Error()
  const [{result}] = await chrome.scripting.executeScript({target:{tabId:tab.id}, func:readProduct})
  if (!result) throw Error()
  heading.textContent = result.title
  document.querySelector("output").textContent = result.price ? "₹" + result.price.toLocaleString("en-IN") : "Price unavailable"
  form.hidden = false
  form.onsubmit = event => {
    event.preventDefault()
    const data = new URLSearchParams({link:result.link, budget:form.querySelector("input").value})
    chrome.tabs.create({url:"https://internet-watchdog.vercel.app/#shop?" + data})
  }
} catch {
  heading.textContent = "Open a product on Amazon India, Flipkart or Croma and try again."
}
