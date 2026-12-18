import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowUpRight, Search, X } from "lucide-react"
import { keys, modes, type Mode, type SearchDraft } from "./SearchHub"
import { ImageSearch } from "./ImageSearch"
import { api, ApiError, type Account, type Watch } from "./api"
import { PriceChart, type PricePoint } from "./PriceChart"

export type Preset = { url: string; condition: Watch["condition"] }
type Result = { url:string; title?:string; matched?:boolean | null; price?:string; in_stock?:boolean | null; error?:string; history?:PricePoint[] }
type Shopping = { configured:boolean; unavailable?:boolean; offers:{title:string;url:string;price:string;store:string;direct:boolean;saved?:boolean;history:PricePoint[]}[] }
type Props = {accountId:string; initial:SearchDraft; record:(entry:SearchDraft)=>void; close:()=>void; signedOut:(message:string)=>void; watch:(preset:Preset)=>void}

export function QuickCheck({accountId,initial,record,close,signedOut,watch}:Props) {
  const modal = useRef<HTMLDialogElement>(null)
  const output = useRef<HTMLDivElement>(null)
  const [mode,setMode] = useState<Mode>(initial.mode)
  const shopping = mode === "product"
  const [query,setQuery] = useState(initial.term ?? "")
  const [links,setLinks] = useState(initial.links?.join("\n") ?? "")
  const [budget,setBudget] = useState(initial.budget ?? "")
  const [currency,setCurrency] = useState(initial.currency ?? "INR")
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState("")
  const [results,setResults] = useState<Result[]>([])
  const [search,setSearch] = useState<Shopping>()
  const [permission,setPermission] = useState(false)
  const productLink = shopping && /^https?:\/\//i.test(query.trim())
  const urls = [...new Set((links.trim() || (productLink ? query : "")).split(/\n/).map(link => link.trim()).filter(Boolean))]
  const byName = shopping && !urls.length
  const condition = shopping ? {kind:"numeric_threshold", operator:"lte", currency, threshold:budget, require_in_stock:false}
    : {kind:"keyword_appears",keyword:query.trim()}
  const searchUrl = "https://www.google.com/search?tbm=shop&q=" + encodeURIComponent(query.trim()+" under "+currency+" "+budget)
  const money = (price:string) => Number(price).toLocaleString(undefined,{style:"currency",currency})
  function comparison(price:string) {
    const delta = Math.round(Number(price)*100) - Math.round(Number(budget)*100)
    if (delta === 0) return "Exact price"
    return (delta > 0 ? "Above budget by " : "Within budget · Save ") + money(String(Math.abs(delta)/100))
  }
  function clear() { setResults([]); setSearch(undefined); setError("") }
  function remember(webOnly=false) {
    const term = query.includes("://") ? "" : query.trim().slice(0,180)
    const clean = urls.filter(url=>/^https:\/\/[^?#@]+$/i.test(url))
    record({mode,term,links:webOnly?[]:clean,budget:shopping && !webOnly?Number(budget).toString():"",currency})
  }
  function switchMode(next:typeof mode, term="") {
    if (next === mode) return
    setMode(next)
    setQuery(term)
    setLinks("")
    setPermission(false)
    clear()
  }
  useEffect(() => {
    const dialog = modal.current!
    dialog.showModal()
    return () => dialog.close()
  },[])
  useEffect(() => {
    if (!busy && (results.length || search || error)) {
      output.current?.scrollIntoView({block:"start"})
    }
  },[busy,results,search,error])
  function failure(err:unknown) {
    return err instanceof ApiError ? err.message : "Couldn’t check this page."
  }
  async function submit(e:FormEvent) {
    e.preventDefault()
    if (busy) return
    clear()
    if (!shopping && !query.trim()) return watch({url:links.trim(),condition:{kind:"text_changed"}})
    if (byName && !query.trim()) return setError("Enter a product or paste a store URL.")
    if (byName && query.trim().length > 140) return setError("Use a product name of up to 140 characters.")
    if (urls.length > 5) return setError("Compare up to five store links at once.")
    if (!byName && !urls.length) return setError("Paste a public HTTPS link.")
    setBusy(true)
    try {
      const current = await api<Account>("/auth/me")
      if (current.id !== accountId) return signedOut("Account changed. Sign in again.")
      if (byName) {
        setSearch(await api<Shopping>("/shopping/search",{product:query.trim(),currency,budget}))
        remember()
      } else {
        const rows = await Promise.all(urls.map(async (url):Promise<Result> => {
          try { return await api<Result>("/websites/check",{url,authorized:permission,condition}) }
          catch (err) {
            if (err instanceof ApiError && err.status === 401) throw err
            return {url,error:failure(err)}
          }
        }))
        const distance = (row:Result) => Math.abs(Number(row.price ?? Infinity)-Number(budget))
        setResults(rows.sort((a,b) => distance(a)-distance(b) || Number(a.price)-Number(b.price)))
        if (rows.some(row=>!row.error)) remember()
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) signedOut("Session expired. Sign in again.")
      else setError(failure(err))
    } finally { setBusy(false) }
  }
  return <dialog className="composer quick" ref={modal} aria-labelledby="quick-title" onCancel={close}>
    <div className="heading"><h2 id="quick-title">New search</h2>
      <button type="button" aria-label="Close" onClick={close}><X size={20}/></button></div>
    <div className="quick-modes" role="group" aria-label="Search type">
      {keys.map(key=>{
        const Icon=modes[key].icon
        return <button key={key} disabled={busy} type="button" aria-pressed={mode===key} onClick={()=>switchMode(key)}><Icon size={17}/>{modes[key].label}</button>
      })}
    </div>
    {mode==="image" || mode==="visual" ? <ImageSearch key={mode} initial={query} visual={mode==="visual"} record={term=>record({mode,term})} onProduct={term=>switchMode("product",term)} /> : <>
    <form onSubmit={submit} onChange={clear}>
      <fieldset disabled={busy}>
        {!shopping ? <>
          <label htmlFor="quick-url">Website URL</label>
          <input id="quick-url" type="url" required maxLength={2048} value={links} placeholder="https://example.org/notices"
            onChange={e => {setLinks(e.target.value); setPermission(false)}}/>
          <label htmlFor="quick-term">Keyword or phrase</label>
          <input id="quick-term" value={query} placeholder="Results declared" onChange={e => setQuery(e.target.value)}/>
          <small>Leave blank to monitor the whole page, or enter a phrase for a one-time search.</small>
          {query.trim() && <a className="search-external" onClick={()=>remember(true)} href={"https://www.google.com/search?q="+encodeURIComponent(query.trim())} target="_blank" rel="noreferrer">Search the web for this phrase <ArrowUpRight size={14}/></a>}
        </> : <>
          <label htmlFor="quick-product">Product name, model or link</label>
          <input id="quick-product" maxLength={2048} value={query} placeholder="e.g. Sony WH-1000XM5" onChange={e => {setQuery(e.target.value);setPermission(false)}}/>
          {byName && query.trim() && <a className="search-external" onClick={()=>remember(true)} href={"https://www.google.com/search?tbm=shop&q="+encodeURIComponent(query.trim())}
            target="_blank" rel="noreferrer">Search across stores on the web <ArrowUpRight size={14}/></a>}
          <label htmlFor="quick-budget">Maximum price or desired price</label>
          <div className="quick-budget">
            <input id="quick-budget" required type="number" min="0.01" max="9999999999999" step="0.01" value={budget} placeholder="25000" onChange={e => setBudget(e.target.value)}/>
            <select aria-label="Currency" value={currency} onChange={e => setCurrency(e.target.value)}>
              <option>INR</option><option>USD</option><option>GBP</option>
            </select>
          </div>
          <label htmlFor="quick-links">Or compare store links</label>
          <textarea id="quick-links" rows={3} value={links} placeholder="Paste up to five product URLs, one per line" onChange={e => {setLinks(e.target.value); setPermission(false)}}/>
          <small>Exact price first, then nearest prices above and below. Price readings are saved to your account.</small>
          <small>{byName ? "Search your price history and Google Shopping via SerpApi when configured. Verify the model and seller."
            : "Only pasted pages are checked. Use one link per store with a single structured offer. Verify the model yourself."}</small>
        </>}
        {!byName && (shopping || query.trim()) && <label className="repeat"><input type="checkbox" required checked={permission} onChange={e => setPermission(e.target.checked)}/>
          I have permission to check these public pages automatically.</label>}
        <button type="submit" className="primary"><Search size={17}/>{busy ? "Checking…" : byName ? "Find products" : shopping ? "Compare prices" : query.trim() ? "Check now" : "Monitor whole page"}</button>
      </fieldset>
    </form>
    <div ref={output} aria-live="polite" className="quick-results">
      {error && <p role="alert" className="error">{error}</p>}
      {search && (!search.configured || search.unavailable) && <p>{search.unavailable ? "Live search is unavailable." : "Live search needs a SerpApi key."} Showing saved listings only. Search Google Shopping and paste store links above to compare new listings.</p>}
      {search && !search.offers.length && <p>No matching prices found.</p>}
      {byName && (search || error) && query.trim() && budget && <a href={searchUrl} target="_blank" rel="noreferrer">Search Google Shopping <ArrowUpRight size={14}/></a>}
      {search?.offers.map((offer,i) => <article key={i}>
        <strong>{money(offer.price)} · {offer.store}</strong>
        <a target="_blank" rel="noreferrer" href={offer.url}>{offer.title} ↗</a>
        {offer.saved && <small>Saved price · Verify current availability</small>}
        <b>{comparison(offer.price)}</b>
        <PriceChart points={offer.history} currency={currency} target={budget}/>
        {!offer.direct && <small>Open the offer and copy the retailer’s product URL for the watch.</small>}
        <button onClick={() => watch({url:offer.direct ? offer.url : "",condition})}>
          {Number(offer.price)>Number(budget) ? "Watch for a price drop →" : "Set up watch →"}</button>
      </article>)}
      {results.map(result => <article key={result.url}>
        <b>{result.title || result.url}</b>
        {result.title && <small>{result.url}</small>}
        {result.error ? <p>{result.error}</p> : <>
          <strong>{result.price ? money(result.price)+" · "+comparison(result.price) : result.matched ? "Keyword found" : "Keyword not found"}</strong>
          {result.history && <PriceChart points={result.history} currency={currency} target={budget}/>}
          {result.price && <small>{result.in_stock == null ? "Stock unknown" : result.in_stock ? "In stock" : "Out of stock"}</small>}
          <button onClick={() => watch({url:result.url,condition})}>Set up watch →</button>
        </>}
      </article>)}
    </div>
    </>}
    <small className="history-hint">Recent searches are saved to your account. Photos and image URLs stay out of history.</small>
  </dialog>
}
