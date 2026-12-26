import { useCallback, useRef, useState } from "react"
import { ArrowUpRight, Camera, Globe2, History, Image, ShoppingBag, X } from "lucide-react"
import { api } from "./api"

export const modes = {
  keyword: {name:"Website", label:"Website", detail:"Check a whole page or a keyword", icon:Globe2},
  product: {name:"Shopping", label:"Product price", detail:"Compare prices and offers", icon:ShoppingBag},
  image: {name:"Image search", label:"Image", detail:"Find pictures or similar images", icon:Image},
  visual: {name:"Shop by image", label:"Shop by image", detail:"Find products from a photo", icon:Camera},
}
export type Mode = keyof typeof modes
export const keys = Object.keys(modes) as Mode[]
export type SearchDraft = {mode:Mode; term?:string; links?:string[]; budget?:string; currency?:string}
type Record = Required<SearchDraft> & {id:string; at:string}
type Open = (draft:SearchDraft)=>void

export function SearchCards({open,disabled}:{open:Open;disabled:boolean}) {
  return <section className="search-cards" aria-label="Search options">
    {keys.map(mode=>{
      const {icon:Icon,name,detail}=modes[mode]
      return <button key={mode} className={mode} disabled={disabled} onClick={()=>open({mode})} title={detail}>
        <span className="mode-icon"><Icon size={18}/></span>
        <strong>{name}</strong><span className="sr-only">{detail}</span><ArrowUpRight className="card-arrow" size={16}/>
      </button>
    })}
  </section>
}

export function useSearches(account:string) {
  const path = "/searches/"+account
  const [records,setRecords]=useState<Record[]>([])
  const [issue,setIssue]=useState("")
  // Serialize reads and edits so a slow refresh cannot restore a removed row.
  const pending=useRef(Promise.resolve())
  const sync=useCallback((method?:"POST"|"DELETE",draft?:SearchDraft,id?:string)=>{
    pending.current=pending.current.then(async()=>{
      try {
        const rows=await api<Record[]>(path+(id?"/"+id:""),draft,method)
        setRecords(rows)
        setIssue("")
      } catch { setIssue("Couldn’t update your search history.") }
    })
  },[path])
  return {records,issue,refresh:sync,save:(entry:SearchDraft)=>sync("POST",entry),remove:(id?:string)=>sync("DELETE",undefined,id)}
}

export function RecentSearches({open,history,full}:{open:Open;history:ReturnType<typeof useSearches>;full:boolean}) {
  const [query,setQuery]=useState("")
  const [confirm,setConfirm]=useState(false)
  const {records,issue,remove}=history
  const shown=full ? records.filter(row=>[row.term,modes[row.mode].name,row.budget,...row.links].join(" ").toLowerCase().includes(query.trim().toLowerCase())) : records.slice(0,5)
  return <section className="search-log">
    <div className="heading"><h2>Recent searches</h2>
      {!!records.length && (full ? <button onClick={()=>setConfirm(true)}>Clear all</button>
        : <button onClick={()=>{location.hash="searches"}}>View all <ArrowUpRight size={14}/></button>)}
    </div>
    {full && records.length>0 && <input className="history-query" aria-label="Search history" type="search" value={query} placeholder="Filter by keyword, website or budget" onChange={e=>setQuery(e.target.value)}/>}
    {full && confirm && <div className="clear-searches"><p>Clear all searches? Monitors and price graphs will stay.</p>
      <button onClick={()=>setConfirm(false)}>Cancel</button>
      <button onClick={()=>{setConfirm(false);void remove()}}>Clear history</button></div>}
    {issue && <p role="alert">{issue}</p>}
    {!records.length && !issue && <div className="log-empty"><History size={28}/><strong>No searches yet</strong>
      <p>Your last 30 searches will appear here. Reopen one to search again.</p></div>}
    {!shown.length && records.length>0 && <p>No searches match this filter.</p>}
    {shown.map(row=>{
      const {icon:Icon,name}=modes[row.mode]
      const title=row.term || row.links[0] || (row.mode==="visual"?"Product photo":row.mode==="image"?"Reverse image search":name)
      return <div key={row.id} className={"search-row "+row.mode}>
        <button className="reopen" onClick={()=>open(row)} title={title}>
          <span className="mode-icon"><Icon size={17}/></span>
          <span><strong>{title}</strong>
            <small>{name}{row.budget && " · "+row.currency+" "+row.budget}</small>
            <time dateTime={row.at}>{new Date(row.at).toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"})}</time>
          </span>
        </button>
        <button aria-label={"Remove search "+title} onClick={()=>void remove(row.id)}><X size={15}/></button>
      </div>
    })}
  </section>
}
