import { useCallback, useEffect, useRef, useState, type ReactNode } from "react"
import { Activity, ArrowUpRight, CheckCircle2, ChevronRight, Star, LogOut, PauseCircle, Plus, Radar, RefreshCw, Search, Settings, LayoutGrid, History, Globe2 } from "lucide-react"
import { api, ApiError, comparisonLabels, rule, type Account, type Watch, type Source } from "./api"
import { CreateWatch } from "./CreateWatch"
import { QuickCheck, type Preset } from "./QuickCheck"
import { interval } from "./interval"
import { WatchPanel, type Verification } from "./WatchPanel"
import { NotificationSettings } from "./NotificationSettings"
import { Alerts } from "./Alerts"
import { RecentSearches, SearchCards, useSearches, type SearchDraft } from "./SearchHub"

type Props = { account: Account; brand: ReactNode; signedOut: (reason?: string) => void; view:"dashboard"|"monitors"|"searches"; draft?:SearchDraft }

export function Dashboard({ account, brand, signedOut,view,draft }: Props) {
  const [data, setData] = useState<{ watches: Watch[]; sources: Source[] }>()
  const [filter, setFilter] = useState("all")
  const [query, setQuery] = useState("")
  const [monitorUrl, setMonitorUrl] = useState("")
  const [sort, setSort] = useState("newest")
  const pinKey = "watchdog:pins:" + account.id
  const [pins, setPins] = useState<string[]>(() => {
    try {
      const ids = JSON.parse(localStorage.getItem(pinKey) ?? "[]")
      return Array.isArray(ids) ? ids.filter(id => typeof id === "string") : []
    } catch { return [] }
  })
  const [history, setHistory] = useState<Record<string, Verification[]>>({})
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const [creating, setCreating] = useState(false)
  const [checking, setChecking] = useState<SearchDraft | undefined>(draft)
  const searches = useSearches(account.id)
  const refreshSearches = searches.refresh
  const [preset, setPreset] = useState<Preset>()
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [selected, setSelected] = useState<string>()
  const [created, setCreated] = useState(false)
  const [stale,setStale] = useState(false)
  const loading = useRef(false)

  function togglePin(id: string) {
    const next = pins.includes(id) ? pins.filter(key => key !== id) : [...pins, id]
    setPins(next)
    try { localStorage.setItem(pinKey, JSON.stringify(next)) }
    catch { setError("Browser storage is unavailable. Pins will reset on reload.") }
  }

  const refresh = useCallback(async () => {
    if (loading.current) return
    loading.current = true
    setBusy(true)
    setError("")
    try {
      const current = await api<Account>("/auth/me")
      if (current.id !== account.id) {
        signedOut("Account changed in another tab. Sign in again.")
        return
      }
      refreshSearches()
      const [watches, sources] = await Promise.all([api<Watch[]>("/watches"), api<Source[]>("/sources")])
      setData({ watches, sources })
      setStale(false)
    } catch (err) {
      if (err instanceof Error && "status" in err && err.status === 401) signedOut("Session expired. Sign in again.")
      else setError("Couldn’t update your watches. Try refreshing.")
    } finally {
      loading.current = false
      setBusy(false)
    }
  }, [account.id, signedOut, refreshSearches])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    if (creating || selected || settingsOpen || checking) return
    window.addEventListener("focus", refresh)
    return () => window.removeEventListener("focus", refresh)
  }, [refresh, creating, selected, settingsOpen, checking])

  const hasActive = data?.watches.some(w=>w.status==="active")
  useEffect(()=>{
    if (!hasActive || busy || leaving || creating || selected || settingsOpen || checking || view==="searches") return
    let cancelled=false
    const timer=window.setInterval(async()=>{
      if (document.hidden || loading.current) return
      try {
        const watches=await api<Watch[]>("/watches?account="+encodeURIComponent(account.id))
        if (cancelled) return
        const known=new Set(data?.watches.map(w=>w.id))
        if (watches.some(w=>!known.has(w.id))) {
          await refresh()
          return
        }
        setData(current=>current && {...current,watches})
        setStale(false)
      } catch (err) {
        if (cancelled) return
        if (err instanceof ApiError && (err.status===401 || err.status===403)) signedOut("Session changed. Sign in again.")
        else setStale(true)
      }
    },60000)
    return ()=>{ cancelled=true; window.clearInterval(timer) }
  },[account.id,hasActive,data,busy,leaving,creating,selected,settingsOpen,checking,view,refresh,signedOut])

  function addWatch(watch: Watch, source?: Source) {
    setData(current => current && { ...current, watches: [watch, ...current.watches],
      sources: source && !current.sources.some(s => s.id === source.id) ? [...current.sources,source] : current.sources })
    setQuery("")
    setMonitorUrl("")
    setFilter("all")
    setError("")
    setCreating(false)
    setCreated(true)
    if(view==="searches") location.hash="monitors"
  }

  async function logout() {
    setLeaving(true)
    try {
      await api("/auth/logout", {})
      signedOut()
    } catch {
      setError("Sign out failed. Please try again.")
      setLeaving(false)
    }
  }

  const watches = data?.watches ?? []
  const sources = new Map(data?.sources.map(s => [s.id, s.canonical_url]))
  const active = watches.filter(w => w.status === "active").length
  const failed = watches.filter(w=>w.stats?.failed).length
  const results = watches.filter(w => (filter === "all" || filter === w.status || (filter==="failed" && w.stats?.failed)) &&
    (rule(w) + " " + (sources.get(w.source_id) ?? "")).toLowerCase().includes(query.trim().toLowerCase()))
  const pinned = new Set(pins)
  results.sort((a,b) => {
    const priority = Number(pinned.has(b.id)) - Number(pinned.has(a.id))
    if (priority) return priority
    if (sort === "interval") return a.interval_seconds - b.interval_seconds
    if (sort === "checked") return (b.stats?.checked_at ?? "").localeCompare(a.stats?.checked_at ?? "")
    if (sort === "site") return (sources.get(a.source_id) ?? "~").localeCompare(sources.get(b.source_id) ?? "~")
    if (sort === "rule") return rule(a).localeCompare(rule(b))
    return 0 // The API returns newest first.
  })

  return <div className="dashboard">
    <header><div className="wrap top">{brand}
      <nav aria-label="Workspace">
        {([["dashboard","Overview",LayoutGrid],["monitors","Monitors",Radar],["searches","Search history",History]] as const).map(([id,label,Icon])=>
          <button key={id} aria-current={view===id?"page":undefined} onClick={()=>{location.hash=id}}><Icon size={16}/>{label}</button>)}
      </nav>
      <div className="account">
        <span className="avatar" title={account.email} aria-label={account.email}>{account.email[0].toUpperCase()}</span>
        <Alerts account={account.id} openWatch={setSelected} disabled={leaving}/>
        <button className="outline settings-link" aria-label="Notification settings" title="Notification settings"
          onClick={() => setSettingsOpen(true)} disabled={leaving}><Settings size={17}/><span>Settings</span></button>
        <button className="outline exit" aria-label="Sign out" title="Sign out" onClick={logout} disabled={leaving}><LogOut size={17}/></button>
      </div>
    </div></header>
    {settingsOpen && <NotificationSettings account={account} signedOut={signedOut} close={() => setSettingsOpen(false)}/>}
    <main className={"wrap overview view-"+view}>
      <div className="heading"><h1>{{dashboard:"Dashboard",monitors:"Monitors",searches:"Search history"}[view]}</h1>
        <div className="actions">
        <button className="outline refresh" aria-label="Refresh" title="Refresh dashboard" disabled={busy} onClick={refresh}><RefreshCw size={16}/></button>
        {data && <button className="outline quick-trigger" disabled={busy || leaving} onClick={() => setChecking({mode:"keyword"})}><Search size={16}/>New search</button>}
        {data && <button className="primary" disabled={busy || leaving} onClick={() => {
          setCreated(false)
          setPreset(undefined)
          setCreating(true)
        }}><Plus size={18}/>New monitor</button>}
        </div>
      </div>
      {checking && <QuickCheck accountId={account.id} initial={checking} record={searches.save} close={() => setChecking(undefined)} signedOut={signedOut}
        watch={value => { setChecking(undefined); setPreset(value); setCreated(false); setCreating(true) }}/>}
      {creating && data && <CreateWatch accountId={account.id} sources={data.sources} prefill={preset}
        close={() => setCreating(false)} saved={addWatch} signedOut={signedOut}/>}
      {selected && <WatchPanel id={selected} accountId={account.id} signedOut={signedOut}
        recent={history[selected] ?? []}
        remember={result => setHistory(current => ({...current,
          [selected]: result ? [result, ...(current[selected] ?? [])].slice(0,5) : [],
        }))}
        close={() => setSelected(undefined)}
        changed={updated => setData(current => current && {
          ...current, watches: current.watches.map(w => w.id === updated.id ? updated : w),
        })}
        removed={() => {
          if (pins.includes(selected)) togglePin(selected)
          setHistory(current => ({...current, [selected]: []}))
          setData(current => current && {...current, watches: current.watches.filter(w => w.id !== selected)})
          setSelected(undefined)
        }}/>}
      {stale && !error && <p role="status">Showing the last available readings. Refresh to try again.</p>}
      {created && <div role="status" className="success"><CheckCircle2 size={18}/><div>Watch created. The first check will establish a baseline.{" "}
        <button className="manage-alerts" onClick={() => setSettingsOpen(true)}>Manage alerts</button></div></div>}
      {error && <p role="alert" className="error">{error}</p>}
      {!data && busy && <p role="status">Loading your watches…</p>}
      {data && <>
        {view!=="searches" && <form className="monitor-site" onSubmit={e => {
          e.preventDefault()
          setCreated(false)
          setPreset({url:monitorUrl.trim(),condition:{kind:"text_changed"}})
          setCreating(true)
        }}>
          <label htmlFor="monitor-url">Monitor a website</label>
          <p>Get a page summary and see what changed since the last check.</p>
          <div>
            <Globe2 aria-hidden size={18}/>
            <input id="monitor-url" type="url" placeholder="https://example.org/updates" required
              maxLength={2048} value={monitorUrl} onChange={e=>setMonitorUrl(e.target.value)}/>
            <button className="primary" disabled={busy || leaving}><Radar size={17}/>Monitor changes</button>
          </div>
        </form>}
        {view!=="monitors" && <SearchCards open={setChecking} disabled={busy || leaving}/>}
        <div className="dashboard-records">
        {view!=="searches" && <section className="panel">
          <div className="toolbar"><h2>My monitors</h2>
            {watches.length > 0 && <div className="watch-tools">
              <select aria-label="Sort watches" value={sort} onChange={e => setSort(e.target.value)}>
                <option value="newest">Newest first</option>
                <option value="checked">Last checked</option>
                <option value="interval">Shortest interval</option>
                <option value="site">Website A–Z</option>
                <option value="rule">Rule A–Z</option>
              </select>
              <div className="field"><Search size={18}/>
              <input type="search" aria-label="Search monitors" placeholder="Find a monitor" value={query} onChange={e => setQuery(e.target.value)}/>
            </div></div>}
          </div>
          <div className="stats">
            {([["all", "All", Radar, watches.length], ["active", "Active", Activity, active],
               ["paused", "Paused", PauseCircle, watches.length - active]] as const).map(([key,label,Icon,count]) =>
              <button key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>
                <Icon size={15}/><span>{label}</span><strong>{count}</strong>
              </button>)}
            {(failed>0 || filter==="failed") && <button className="failed-filter" aria-pressed={filter==="failed"} onClick={()=>setFilter("failed")}>Failed check <strong>{failed}</strong></button>}
          </div>
          {results.length === 0 ? <div className="empty" role="status">
            <Radar size={42}/>
            <h3>{watches.length ? "No matching watches" : "No watches yet"}</h3>
            {watches.length ? <button onClick={() => {setFilter("all"); setQuery("")}}>Clear filters</button>
              : <button onClick={()=>{setPreset(undefined);setCreating(true)}}>Create your first monitor <ChevronRight size={16}/></button>}
          </div> : <ul>{results.map(watch => {
            const url = sources.get(watch.source_id)
            return <li key={watch.id}>
              <button className="pin-watch" aria-pressed={pinned.has(watch.id)}
                aria-label={(pinned.has(watch.id) ? "Unpin " : "Pin ") + rule(watch)}
                title={pinned.has(watch.id) ? "Unpin watch" : "Pin to top"}
                onClick={() => togglePin(watch.id)}>
                <Star size={19} fill={pinned.has(watch.id) ? "currentColor" : "none"}/>
              </button>
              <div><h3>{rule(watch)}</h3>
                {url ? <a title={url} href={url} target="_blank" rel="noreferrer">{url} <ArrowUpRight size={14}/></a> : <p>Source unavailable</p>}
                <small className={"monitor-reading"+(watch.stats?.failed?" has-error":"")}>
                  {watch.stats?.checked_at ? <>{watch.stats.count.toLocaleString()} {watch.stats.count===1?"check":"checks"} · {watch.stats.comparison ? comparisonLabels[watch.stats.comparison]+" · " : watch.stats.failed?"Failed":"Last checked"} <time dateTime={watch.stats.checked_at}>{new Date(watch.stats.checked_at).toLocaleString(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"})}</time></>
                    : watch.status==="active" && watch.created_at ? "Waiting for first check" : "No checks yet"}
                </small>
                {watch.created_at && (!watch.stats?.checked_at || view==="monitors") && <small className="monitor-date">Created {new Date(watch.created_at).toLocaleDateString(undefined,{dateStyle:"medium"})}</small>}
              </div>
              <span>{interval(watch.interval_seconds)}</span><strong className={watch.status}>{watch.status}</strong>
              <button className="details-link" disabled={busy || leaving} aria-label={"Details for " + rule(watch)}
                onClick={() => { setCreated(false); setSelected(watch.id) }}>Details<ChevronRight size={16}/></button>
            </li>
          })}</ul>}
        </section>}
        {view!=="monitors" && <RecentSearches history={searches} open={setChecking} full={view==="searches"}/>}
        </div>
      </>}
    </main>
  </div>
}
