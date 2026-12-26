import { useCallback, useEffect, useRef, useState } from "react"
import { Bell, CheckCheck, ChevronRight, RefreshCw, X } from "lucide-react"
import { api, ApiError } from "./api"

type Alert = {
  id:string
  watch_id:string
  at:string
  source:string
  headline:string
  detail:string
}

function readIds(key:string):string[] {
  try {
    const stored = JSON.parse(localStorage.getItem(key) || "[]")
    return Array.isArray(stored) ? stored.filter(id=>typeof id==="string") : []
  } catch { return [] }
}

export function Alerts({account,openWatch,disabled}:{account:string;openWatch:(id:string)=>void;disabled:boolean}) {
  const key = "watchdog:alerts:"+account
  const dialog = useRef<HTMLDialogElement>(null)
  const [rows,setRows] = useState<Alert[]>([])
  const [read,setRead] = useState(()=>readIds(key))
  const [error,setError] = useState(false)
  const [busy,setBusy] = useState(false)
  const pending = useRef(false)
  const refresh = useCallback(async()=>{
    if (pending.current || document.hidden) return
    pending.current=true
    setBusy(true)
    try {
      const data=await api<Alert[]>("/alerts?account="+encodeURIComponent(account))
      if (!Array.isArray(data)) throw new Error()
      setRows(data)
      setError(false)
    } catch (err) {
      if (err instanceof ApiError && (err.status===401 || err.status===403)) setRows([])
      setError(true)
    }
    finally { setBusy(false); pending.current=false }
  },[account])

  useEffect(()=>{
    void refresh()
    const timer=window.setInterval(refresh,60000)
    const sync=(e:StorageEvent)=>{ if(e.key===key) setRead(readIds(key)) }
    window.addEventListener("storage",sync)
    document.addEventListener("visibilitychange",refresh)
    return ()=>{
      window.clearInterval(timer)
      window.removeEventListener("storage",sync)
      document.removeEventListener("visibilitychange",refresh)
    }
  },[key,refresh])

  function mark(ids:string[]) {
    const next=[...new Set([...ids,...read])].slice(0,100)
    setRead(next)
    try { localStorage.setItem(key,JSON.stringify(next)) } catch { /* Keep in memory. */ }
  }
  const unread=rows.filter(row=>!read.includes(row.id)).length
  return <>
    <button type="button" className="outline alert-toggle" aria-label="Alerts inbox" aria-haspopup="dialog"
      title={"Alerts inbox · "+unread+" unread"} disabled={disabled}
      onClick={()=>{dialog.current?.showModal(); void refresh()}}>
      <Bell size={18}/>{unread>0 && <b aria-hidden>{unread}</b>}
    </button>
    <dialog ref={dialog} className="composer alert-inbox" aria-labelledby="inbox-title">
      <div className="heading">
        <h2 id="inbox-title">Alerts inbox</h2>
        <button aria-label="Refresh alerts" onClick={refresh} disabled={busy}><RefreshCw size={18}/></button>
        <button aria-label="Close alerts" onClick={()=>dialog.current?.close()}><X size={20}/></button>
      </div>
      <div className="inbox-summary">
        <small role="status">{unread} unread on this browser</small>
        <button disabled={!unread} onClick={()=>mark(rows.map(row=>row.id))}><CheckCheck size={17}/>Mark all read</button>
      </div>
      {error && <p role="alert">Couldn’t refresh alerts. Try again.</p>}
      {!rows.length && !error && <p>{busy?"Checking alerts…":"No alerts yet. When a monitor matches, its update will appear here."}</p>}
      {rows.map(row=><button key={row.id} className="inbox-row" data-unread={!read.includes(row.id)}
        onClick={()=>{ mark([row.id]); dialog.current?.close(); openWatch(row.watch_id) }}>
        <span><strong>{row.headline}</strong>
          <small>{new URL(row.source).hostname} · {new Date(row.at).toLocaleString()}</small>
          {row.detail && <span>{row.detail}</span>}
        </span><ChevronRight size={17}/>
      </button>)}
      {rows.length===30 && <small>Latest 30 alerts. Open a monitor for its full history.</small>}
    </dialog>
  </>
}
