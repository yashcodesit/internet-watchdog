import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowUpRight, Search, X } from "lucide-react"
import { keys, modes, type Mode, type SearchDraft } from "./SearchHub"
import { ImageSearch } from "./ImageSearch"
import { api, ApiError, type Account, type PageReport, type Watch } from "./api"
import { PriceChart, type PricePoint } from "./PriceChart"

export type Preset = { url: string; listing?:{title:string; url:string}; condition: Watch["condition"] }
type Result = { url:string; report?:PageReport; checked_at?:string; title?:string; matched?:boolean | null; price?:string; in_stock?:boolean | null; error?:string; history?:PricePoint[] }
type Shopping = { product_links?:{title:string;url:string;store:string}[]; amazon_enabled?:boolean; stores_checked?:number; stores_total?:number; configured:boolean; unavailable?:boolean; offers:{title:string;url:string;price:string;store:string;direct:boolean;via?:string;checked_at?:string;in_stock?:boolean;saved?:boolean;history:PricePoint[]}[] }
type Props = {accountId:string; initial:SearchDraft; record:(entry:SearchDraft)=>void; close:()=>void; signedOut:(message:string)=>void; watch:(preset:Preset)=>void}

function amazonProductLink(url:string) {
  const id=/^https:\/\/(?:www\.)?amazon\.in\/(?:[^/?#]+\/)?(?:dp|gp\/product)\/(B[A-Z0-9]{9}|[0-9]{9}[0-9X])(?:[/?#]|$)/i.exec(url)?.[1]
  return id ? "https://www.amazon.in/dp/"+id.toUpperCase() : undefined
}

export function QuickCheck({accountId,initial,record,close,signedOut,watch}:Props) {
  const modal = useRef<HTMLDialogElement>(null)
  const output = useRef<HTMLDivElement>(null)
  const [mode,setMode] = useState<Mode>(initial.mode)
  const shopping = mode === "product"
  const [query,setQuery] = useState(initial.term ?? "")
  const [links,setLinks] = useState(initial.links?.join("\n") ?? "")
  const [budget,setBudget] = useState(initial.budget ?? "")
  const [currency,setCurrency] = useState(initial.currency ?? "INR")
  const [publicOnly,setPublicOnly] = useState(()=>{
    try { return localStorage.getItem("publicShopping:"+accountId)==="true" }
    catch { return false }
  })
  const [sort,setSort] = useState("closest")
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState("")
  const [results,setResults] = useState<Result[]>([])
  const [search,setSearch] = useState<Shopping>()
  const [permission,setPermission] = useState(false)
  const productLink = shopping && /^https?:\/\//i.test(query.trim())
  const urls = [...new Set((links.trim() || (productLink ? query : "")).split(/\n/).map(link => link.trim()).filter(Boolean))]
  const byName = shopping && !urls.length
  const condition = shopping ? {kind:"numeric_threshold", operator:"lte", currency, threshold:budget, require_in_stock:false}
    : query.trim() ? {kind:"keyword_appears",keyword:query.trim()} : {kind:"text_changed",include_product:true}
  const searchUrl = "https://www.google.com/search?tbm=shop&q=" + encodeURIComponent(query.trim()+" under "+currency+" "+budget)
  const money = (price:string) => Number(price).toLocaleString(currency==="INR"?"en-IN":undefined,{style:"currency",currency,minimumFractionDigits:0})
  const offers=search?.offers ?? []
  const fresh=offers.filter(o=>!o.saved)
  const missingPrices=search?.product_links ?? []
  const missingStores=currency==="INR" && search ? [
    {name:"Amazon",url:"https://www.amazon.in/s?k="},
    {name:"Flipkart",url:"https://www.flipkart.com/search?q="},
    {name:"Croma",url:"https://www.croma.com/searchB?q="},
  ].filter(({name})=>![...fresh.filter(o=>o.direct),...missingPrices].some(o=>o.store===name)) : []
  const firstByStore=new Map<string,typeof offers[number]>()
  for(const offer of fresh) if(!firstByStore.has(offer.store)) firstByStore.set(offer.store,offer)
  const ordered=sort==="lowest" ? [...offers].sort((a,b)=>Number(a.price)-Number(b.price))
    : sort==="budget" ? offers.filter(o=>Number(o.price)<=Number(budget))
    : search?.stores_total && fresh.length
      ? [...firstByStore.values(),...fresh.filter(o=>firstByStore.get(o.store)!==o),...offers.filter(o=>o.saved)] : offers
  function comparison(price:string) {
    const delta = Math.round(Number(price)*100) - Math.round(Number(budget)*100)
    if (delta === 0) return "Exact price"
    return (delta > 0 ? "Above budget by " : "Within budget · Save ") + money(String(Math.abs(delta)/100))
  }
  function actions(url:string, price:string, direct=true, available=true, title="Store listing") {
    const above=Number(price)>Number(budget)
    return <>
      {above && !direct && <small>To watch this offer, paste the final retailer URL. Scheduled checks depend on store access.</small>}
      <div className="purchase-actions">
        <a href={url} target="_blank" rel="noopener noreferrer">{available?"Buy":direct?"Check availability":"View offer"} <ArrowUpRight size={15}/></a>
        {above && <button type="button" onClick={()=>watch({url:direct ? url : "",condition,listing:direct ? undefined : {url,title}})}>Set up watch</button>}
      </div>
    </>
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
  async function submit(e?:FormEvent) {
    e?.preventDefault()
    if (busy) return
    clear()
    if (byName && !query.trim()) return setError("Enter a product or paste a store URL.")
    if (byName && query.trim().length > 140) return setError("Use a product name of up to 140 characters.")
    if (urls.length > 5) return setError("Compare up to five store links at once.")
    if (!byName && !urls.length) return setError("Paste a public HTTPS link.")
    setBusy(true)
    try {
      const current = await api<Account>("/auth/me")
      if (current.id !== accountId) return signedOut("Account changed. Sign in again.")
      if (byName) {
        const mode = currency==="INR" && publicOnly ? {public_only:true} : {}
        setSearch(await api<Shopping>("/shopping/search",{product:query.trim(),currency,budget,...mode}))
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
          <small>Leave blank to inspect public text, links, images, forms and structured data. Content loaded only by JavaScript may be missing.</small>
          {query.trim() && <a className="search-external" onClick={()=>remember(true)} href={"https://www.google.com/search?q="+encodeURIComponent(query.trim())} target="_blank" rel="noreferrer">Search the web for this phrase <ArrowUpRight size={14}/></a>}
        </> : <>
          <label htmlFor="quick-product">Product name, model or link</label>
          <input id="quick-product" maxLength={2048} value={query} placeholder="e.g. Logitech M170 or running shoes" onChange={e => {setQuery(e.target.value);setPermission(false)}}/>
          <label htmlFor="quick-budget">Maximum price or desired price</label>
          <div className="quick-budget">
            <input id="quick-budget" required type="number" min="0.01" max="9999999999999" step="0.01" value={budget} placeholder="25000" onChange={e => setBudget(e.target.value)}/>
            <select aria-label="Currency" value={currency} onChange={e => setCurrency(e.target.value)}>
              <option>INR</option><option>USD</option><option>GBP</option>
            </select>
          </div>
          {byName && currency==="INR" && <>
            <label className="repeat"><input type="checkbox" checked={publicOnly} onChange={e=>{
              const checked=e.target.checked
              setPublicOnly(checked)
              try { localStorage.setItem("publicShopping:"+accountId,String(checked)) }
              catch { /* The choice still applies to the current search. */ }
            }}/>Public pages only</label>
            <small>{publicOnly ? "Read Amazon India, Flipkart, Croma and Smartprix pages. Skip shopping APIs and saved offers." : "Include public pages and store catalogues for wider coverage."}</small>
          </>}
          <label htmlFor="quick-links">Or compare store links</label>
          <textarea id="quick-links" rows={2} value={links} placeholder="Paste up to five product URLs, one per line" onChange={e => {setLinks(e.target.value); setPermission(false)}}/>
          <small>{byName ? (currency==="INR" ? "Search by product, brand or model. Include the size, colour or capacity for a closer match." : "Search available shopping listings and saved prices.")
            : "Only pasted pages are checked. Use one link per store with a single structured offer. Verify the model yourself."}</small>
        </>}
        {!byName && <label className="repeat"><input type="checkbox" required checked={permission} onChange={e => setPermission(e.target.checked)}/>
          I have permission to check these public pages automatically.</label>}
        <button type="submit" className="primary"><Search size={17}/>{busy ? "Checking…" : byName ? "Find products" : shopping ? "Compare prices" : query.trim() ? "Check now" : "Check whole page"}</button>
        {!shopping && !query.trim() && <button className="search-external" type="button" disabled={!links.trim()}
          onClick={()=>watch({url:links.trim(),condition})}>Monitor whole page</button>}
      </fieldset>
    </form>
    <div ref={output} aria-live="polite" className="quick-results">
      {error && <p role="alert" className="error">{error}</p>}
      {search && <div className="offer-heading">
        <strong>{fresh.length ? (firstByStore.size+" "+(firstByStore.size===1?"store":"stores")+" · "+query.trim()) : "Store prices"}</strong>
        {search.configured && <button type="button" disabled={busy} onClick={()=>submit()}>Refresh prices</button>}
      </div>}
      {!!search?.stores_total && <small>{search.stores_checked} of {search.stores_total} sources checked. {fresh.length ? "Confirm the variant and final price at checkout." : ""}</small>}
      {offers.length>0 && <select aria-label="Order or filter prices" value={sort} onChange={e=>setSort(e.target.value)}>
        <option value="closest">{search?.stores_total ? "Closest to budget per store" : "Closest to budget"}</option>
        <option value="lowest">Lowest price first</option>
        <option value="budget">Within budget only</option>
      </select>}
      {offers.length>0 && ordered.length===0 && <p>All matches are above budget. Choose another sort to see them and set up a watch.</p>}
      {search?.amazon_enabled && fresh.some(o=>o.store==="Amazon") && <small>As an Amazon Associate I earn from qualifying purchases.</small>}
      {search && !fresh.length && (!search.product_links?.length || offers.length>0) && <p>{search.unavailable ? "Stores could not be reached. Please retry." : !search.configured ? "Live search is unavailable for this currency." : "No matching prices returned. Try a shorter model name."}
        {offers.length>0 && " Showing saved prices only."}</p>}
      {ordered.map((offer,i) => <article className="store-offer" key={offer.url+offer.store+i}>
        <div className="offer-heading">
          <a target="_blank" rel="noreferrer" href={offer.url}>{offer.store} <ArrowUpRight size={15}/></a>
          <strong>{money(offer.price)}</strong>
        </div>
        <span>{offer.title}</span>
        {offer.via && <small>{offer.direct ? "Listing price from" : "Comparison price from"} {offer.via}. Confirm the seller, variant and price on the store page.</small>}
        <b className={Number(offer.price)>Number(budget)?"over-budget":""}>{comparison(offer.price)}</b>
        {offer.saved ? <small>Saved price · Verify current availability</small> :
          offer.checked_at && <small>{offer.via ? "Via "+offer.via+" · " : offer.direct && "Direct from store · "}{offer.in_stock ? "Listed in stock · " : "Stock unconfirmed · "}Checked {new Date(offer.checked_at).toLocaleString()}</small>}
        {offer.history.length>1 && <PriceChart points={offer.history} currency={currency} target={budget}/>}
        {offer.store==="Croma" && Number(offer.price)>Number(budget) && <small>Croma may block scheduled checks. Use Refresh prices here if your watch cannot read the page.</small>}
        {actions(offer.url,offer.price,offer.direct,!offer.saved && offer.direct && offer.in_stock!==false,offer.title)}
      </article>)}
      {[...new Set(missingPrices.map(item=>item.store))].map(store=><section key={store} className="amazon-links">
        <strong>{store} · {fresh.some(o=>o.store===store && o.via) ? "Direct price unavailable" : "Price unavailable"}</strong>
        {missingPrices.filter(link=>link.store===store).map(link=><a key={link.url} href={link.url} target="_blank" rel="noopener noreferrer">{link.title} <ArrowUpRight size={15}/></a>)}
      </section>)}
      {!!missingStores.length && <section className="amazon-links">
        <small>Open a direct store search when no product link is available.</small>
        {missingStores.map(({name,url})=><a key={name} target="_blank" rel="noopener noreferrer" href={url+encodeURIComponent(query.trim())}>Search {name} <ArrowUpRight size={15}/></a>)}
      </section>}
      {byName && (search || error) && query.trim() && budget && <a href={searchUrl} target="_blank" rel="noreferrer">Search Google Shopping <ArrowUpRight size={14}/></a>}
      {results.map(result => <article key={result.url}>
        <b>{result.title || result.url}</b>
        {result.title && <small>{result.url}</small>}
        {result.error && shopping && amazonProductLink(result.url)
          ? <a href={amazonProductLink(result.url)} target="_blank" rel="noopener noreferrer">Price unavailable · View on Amazon <ArrowUpRight size={15}/></a>
          : result.error ? <p>{result.error}</p> : <>
          {result.report ? <>
            <strong>Page summary</strong>
            {result.report.summary.map((line,i)=><span key={i}>{line}</span>)}
            <small>Checked {result.checked_at && new Date(result.checked_at).toLocaleString()}. A scheduled monitor compares future readings with its first successful check.</small>
          </> : <strong>{result.price ? money(result.price)+" · "+comparison(result.price) : result.matched ? "Keyword found" : "Keyword not found"}</strong>}
          {result.history && <PriceChart points={result.history} currency={currency} target={budget}/>}
          {result.price && <small>{result.in_stock == null ? "Stock unknown" : result.in_stock ? "In stock" : "Out of stock"}</small>}
          {result.price ? actions(result.url,result.price,true,result.in_stock!==false)
            : <button onClick={() => watch({url:result.url,condition})}>Set up watch →</button>}
        </>}
      </article>)}
    </div>
    </>}
    <small className="history-hint">Recent searches are saved to your account. Photos and image URLs stay out of history.</small>
  </dialog>
}
