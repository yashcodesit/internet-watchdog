import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowUpRight, Camera, Search } from "lucide-react"

type Photo = { title:string; thumbnail:string; page:string; original:string }
type FilePage = { title:string; index:number; imageinfo?:{thumburl:string; url:string; descriptionurl:string; mime:string}[] }

function allowed(value:string, hosts:string[]) {
  try {
    const url = new URL(value)
    return url.protocol==="https:" && !url.username && !url.password && !url.port && hosts.includes(url.hostname)
  } catch { return false }
}

function photos(pages:FilePage[]) {
  const media = ["upload.wikimedia.org","thumb.wikimedia.org"]
  return pages.sort((a,b)=>a.index-b.index).flatMap(page=>{
    const info = page.imageinfo?.[0]
    if (!info?.mime.startsWith("image/") || !allowed(info.thumburl,media) ||
        !allowed(info.url,media) || !allowed(info.descriptionurl,["commons.wikimedia.org"])) return []
    return [{title:page.title.replace(/^File:/,""), thumbnail:info.thumburl, page:info.descriptionurl, original:info.url}]
  }).slice(0,12)
}

function lens(url:string) {
  return "https://lens.google.com/uploadbyurl?url=" + encodeURIComponent(url)
}

function publicImage(value:string) {
  try {
    const url = new URL(value)
    return url.protocol==="https:" && !url.username && !url.password && !url.port &&
      !url.search && !url.hash && /\.[a-z]{2,}$/.test(url.hostname) &&
      !/\.(local|internal|localhost|lan|home|test|invalid)$/.test(url.hostname)
  } catch { return false }
}

export function ImageSearch({onProduct}:{onProduct:(query:string)=>void}) {
  const [value,setValue] = useState("")
  const [results,setResults] = useState<Photo[]>()
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState(false)
  const active = useRef<AbortController | null>(null)
  useEffect(()=>()=>active.current?.abort(),[])
  const term = value.trim()
  const link = /^[a-z][a-z\d+.-]*:/i.test(term) || term.startsWith("//")
  async function submit(e:FormEvent) {
    e.preventDefault()
    if (busy || !term || link || term.length>140) return
    setBusy(true)
    setError(false)
    setResults(undefined)
    const controller = new AbortController()
    active.current = controller
    const params = new URLSearchParams({
      origin:"*", action:"query", format:"json", formatversion:"2", generator:"search",
      gsrsearch:term, gsrnamespace:"6", gsrlimit:"18", prop:"imageinfo", iiprop:"url|mime", iiurlwidth:"320",
    })
    try {
      const response = await fetch("https://commons.wikimedia.org/w/api.php?"+params,{
        credentials:"omit", referrerPolicy:"no-referrer", redirect:"error",
        signal:AbortSignal.any([controller.signal,AbortSignal.timeout(15000)]),
      })
      const data = await response.json()
      if (!response.ok || data.error) throw new Error()
      setResults(photos(data.query?.pages ?? []))
    } catch {
      if (!controller.signal.aborted) setError(true)
    } finally { setBusy(false) }
  }
  return <section className="image-search">
    <form onSubmit={submit}>
      <label htmlFor="image-term">Image description or public image URL</label>
      <input id="image-term" placeholder="e.g. snow leopard or https://…" required disabled={busy}
        maxLength={2048} value={value} onChange={e=>{setValue(e.target.value);setResults(undefined);setError(false)}}/>
      {link ? <>
        <small>Google Lens receives your image URL when you open the link. Use a public photo without private information.</small>
        {publicImage(term) ? <a className="primary" href={lens(term)} target="_blank" rel="noreferrer">Find similar images on Google Lens <ArrowUpRight size={16}/></a>
          : <p role="alert" className="error">Use a public HTTPS image link without credentials, query parameters or fragments.</p>}
      </> : <>
        <small>Search Wikimedia Commons by description. Open a photo for the creator, licence and original file.</small>
        {term.length>140 && <p role="alert" className="error">Use up to 140 characters.</p>}
        <button type="submit" className="primary" disabled={busy || !term || term.length>140}><Search size={17}/>{busy?"Searching…":"Find images"}</button>
      </>}
    </form>
    <a className="search-external" href="https://images.google.com/" target="_blank" rel="noreferrer"><Camera size={17}/>Use a photo from your device <ArrowUpRight size={14}/></a>
    <small>In Google Images, select the camera and upload a photo. Watchdog doesn’t receive the file.</small>
    {error && <p role="alert" className="error">Couldn’t reach Wikimedia Commons. Try again or search Google Images.</p>}
    {results && <p role="status">{results.length ? results.length+(results.length===1?" image":" images")+" from Wikimedia Commons" : "No matching images. Try fewer words."}</p>}
    {!link && term && term.length<=140 && <div className="image-actions">
      <a className="search-external" target="_blank" rel="noreferrer" href={"https://www.google.com/search?tbm=isch&q="+encodeURIComponent(term)}>Search Google Images ↗</a>
      <button type="button" onClick={()=>onProduct(term)}>Check product prices →</button>
    </div>}
    <div className="image-grid">{results?.map(photo=><article key={photo.page}>
      <a target="_blank" rel="noreferrer" href={photo.page}>
        <img loading="lazy" referrerPolicy="no-referrer" src={photo.thumbnail} alt="" onError={e=>{e.currentTarget.hidden=true}}/>
        <span>{photo.title}</span>
      </a>
      <a href={lens(photo.original)} target="_blank" rel="noreferrer">Similar on Lens ↗</a>
    </article>)}</div>
  </section>
}
