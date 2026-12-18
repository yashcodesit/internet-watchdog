import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowRight, Check, Clock3, Globe2, Radar, X } from "lucide-react"
import { api, ApiError, rule, type Account, type Preview, type Source, type Watch, type WatchDraft } from "./api"
import { interval, units } from "./interval"

const rules = [
  ["keyword_appears", "A keyword appears"],
  ["text_changed", "Website content changes"],
  ["numeric_threshold", "Price reaches a target"],
  ["stock", "Stock availability changes"],
  ["result_declared", "Exam result declaration published"],
  ["admission_open", "Admissions or registration open"],
] as const

const website: Source = { id: "custom", canonical_url: "", adapter: "html",
  minimum_interval_seconds: 900, condition_kinds: ["keyword_appears","text_changed","numeric_threshold","stock"] }

function options(source: Source) {
  return rules.filter(([kind]) => source.condition_kinds.includes(kind))
}

type Props = {
  prefill?: import("./QuickCheck").Preset
  existing?: Watch
  accountId: string
  sources: Source[]
  close: () => void
  saved: (watch: Watch, source?: Source) => void
  signedOut: (message: string) => void
}

function Review({ preview, editing }: { preview: Preview; editing: boolean }) {
  const { source, condition, alert_policy } = preview
  return <div className="review">
    <p>The rule is valid. Previewing it doesn’t fetch the page or start monitoring.</p>
    <dl>
      <dt><Globe2 size={16}/>Source</dt>
      <dd>{source.canonical_url}</dd>
      <dt><Radar size={16}/>Alert when</dt>
      <dd>{condition.kind === "keyword_appears"
        ? <>“{condition.keyword}” appears in the title or text.</>
        : condition.kind === "text_changed" ? "Report additions, edits and removals since the last successful check." : rule(preview)}</dd>
      <dt><Clock3 size={16}/>Check interval</dt>
      <dd>{interval(preview.interval_seconds)}</dd>
    </dl>
    <p>{editing ? "Changing the rule resets comparisons and keeps past events." : alert_policy.alert_initial ? "The first check can trigger an alert." : "The first check sets a baseline."} {alert_policy.rearm
      ? "You’ll be alerted each time the rule matches a new change."
      : "You’ll be alerted only on the first match per item."}</p>
  </div>
}

export function CreateWatch({ accountId, sources, close, saved, signedOut, existing, prefill }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const available = sources.filter(s => options(s).length > 0)
  if (!existing) available.push(website)
  const [sourceId, setSourceId] = useState(existing?.source_id ?? (prefill ? website.id : available[0]?.id))
  const source = available.find(s => s.id === sourceId)
  const custom = sourceId === website.id
  const [url, setUrl] = useState(prefill?.url ?? "")
  const preset = existing?.condition ?? prefill?.condition
  const [authorized, setAuthorized] = useState(false)
  const [currency, setCurrency] = useState(preset?.currency ?? "INR")
  const [threshold, setThreshold] = useState(preset?.threshold ?? "")
  const [operator, setOperator] = useState(preset?.operator ?? "lt")
  const [stock, setStock] = useState(existing?.condition.in_stock ?? true)
  const [requireStock, setRequireStock] = useState(existing?.condition.require_in_stock ?? false)
  const [includeProduct,setIncludeProduct] = useState(existing?.condition.kind === "text_changed" ? !!existing.condition.include_product : true)
  const [initial, setInitial] = useState(existing?.alert_policy.alert_initial ?? false)
  const [kind, setKind] = useState(preset?.kind ?? (custom ? "text_changed" : source ? options(source)[0][0] : ""))
  const [keyword, setKeyword] = useState(preset?.keyword ?? "")
  const [exam, setExam] = useState(existing?.condition.exam ?? "")
  const [year, setYear] = useState(String(existing?.condition.year ?? ""))
  const [session, setSession] = useState(String(existing?.condition.session ?? ""))
  const initialUnit = existing ? units.find(([size]) => existing.interval_seconds % size === 0)![0] : 60
  const [unit, setUnit] = useState<number>(initialUnit)
  const [amount, setAmount] = useState(String(existing ? existing.interval_seconds / initialUnit :
    Math.max(5, Math.ceil((source?.minimum_interval_seconds ?? 0) / 60))))
  const [rearm, setRearm] = useState(existing?.alert_policy.rearm ?? true)
  const [preview, setPreview] = useState<Preview>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [uncertain, setUncertain] = useState(false)

  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])

  useEffect(() => {
    title.current?.focus()
    dialog.current?.scrollTo(0, 0)
  }, [preview])

  function selectSource(id: string) {
    const next = available.find(s => s.id === id)!
    setSourceId(id)
    if (id === website.id) setKind("text_changed")
    else if (!next.condition_kinds.includes(kind)) setKind(options(next)[0][0])
    if (Number(amount) * unit < next.minimum_interval_seconds) {
      setAmount(String(Math.ceil(next.minimum_interval_seconds / unit)))
    }
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy || !source || uncertain) return
    if (!preview && kind === "keyword_appears" && !keyword.trim()) {
      setError("Enter a keyword or phrase.")
      return
    }
    setBusy(true)
    setError("")
    let saving = false
    try {
      const current = await api<Account>("/auth/me")
      if (current.id !== accountId) {
        signedOut("Account changed. Sign in again before creating a watch.")
        return
      }
      if (preview) {
        const { source_id, condition, interval_seconds, alert_policy } = preview
        saving = true
        const fields = { condition, interval_seconds, alert_policy }
        if (custom) {
          const watch = await api<Watch>("/websites", {url:preview.source.canonical_url, authorized, ...fields})
          saved(watch, {...preview.source, id:watch.source_id})
        } else saved(existing ? await api<Watch>("/watches/" + existing.id, fields, "PATCH")
          : await api<Watch>("/watches", { source_id, ...fields }))
      } else {
        const draft: WatchDraft = {
          source_id: source.id,
          condition: kind === "keyword_appears" ? { kind, keyword: keyword.trim() }
            : kind === "result_declared" || kind === "admission_open" ? {
              kind, exam: exam.trim() || undefined, year: year ? Number(year) : undefined,
              session: session ? Number(session) : undefined,
            }
            : kind === "numeric_threshold" ? {kind, currency: currency.toUpperCase(), threshold, operator, require_in_stock:requireStock}
            : kind === "stock" ? {kind, in_stock:stock} : { kind: "text_changed",
              include_product: (custom || source.condition_kinds.includes("numeric_threshold")) && includeProduct || undefined },
          interval_seconds: Number(amount) * unit,
          alert_policy: { rearm, alert_initial: (kind === "stock" || kind === "numeric_threshold") && initial },
        }
        if (custom) {
          const {condition, interval_seconds, alert_policy} = draft
          const result = await api<{url:string}>("/websites/preview", {
            url:url.trim(), authorized, condition, interval_seconds, alert_policy,
          })
          setPreview({...draft,source:{...website,canonical_url:result.url}})
        } else setPreview(await api<Preview>("/watches/preview", draft))
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        signedOut("Session expired. Sign in again.")
      } else if (saving && (!(err instanceof ApiError) || !err.status || err.status >= 500 || err.status < 400)) {
        setUncertain(true)
        setError("Couldn’t confirm whether the watch was saved. Close this window and refresh your watches before trying again.")
      } else {
        setError(err instanceof ApiError ? err.message : "Couldn’t validate this rule. Please try again.")
      }
    } finally {
      setBusy(false)
    }
  }

  return <dialog className="composer" ref={dialog} aria-labelledby="watch-title"
    onCancel={e => { e.preventDefault(); if (!busy) close() }}>
    <div className="heading">
      <h2 id="watch-title" ref={title} tabIndex={-1}>{preview ? "Review watch" : existing ? "Edit watch" : "New monitor"}</h2>
      <button type="button" aria-label="Close" disabled={busy} onClick={close}><X size={20}/></button>
    </div>
    {!source ? <div className="empty">
      <Globe2 size={36}/>
      <h3>No supported sources yet</h3>
      <p>Only reviewed public sources can be monitored. Refresh the dashboard after a source is added.</p>
      <button onClick={close}>Back to dashboard</button>
    </div> : <form onSubmit={submit} onChange={() => setError("")}>
      {preview ? <Review preview={preview} editing={!!existing}/> : <fieldset disabled={busy}>
        <div className="source-choice"><label htmlFor="watch-source">Source</label>
          {!existing && !custom && <button type="button" onClick={() => selectSource(website.id)}>+ Enter website URL</button>}
        </div>
        <select id="watch-source" disabled={!!existing} value={source.id} onChange={e => selectSource(e.target.value)}>
          {available.map(s => <option key={s.id} value={s.id}>{s.canonical_url || "Custom website"}</option>)}
        </select>
        {custom && <>
          {prefill?.listing && <a className="search-external" href={prefill.listing.url} target="_blank" rel="noreferrer">Open offer · {prefill.listing.title} ↗</a>}
          <label htmlFor="watch-url">Website URL</label>
          <input id="watch-url" type="url" required maxLength={2048} placeholder="https://example.org/notices"
            value={url} onChange={e => setUrl(e.target.value)}/>
          <small>Use the final public HTTPS page. No sign-in, secret links or JavaScript-only content.</small>
          <label className="repeat"><input type="checkbox" required checked={authorized} onChange={e => setAuthorized(e.target.checked)}/>
            I have permission to monitor this page automatically.</label>
        </>}
        <label htmlFor="watch-kind">Alert when</label>
        <select id="watch-kind" value={kind} onChange={e => setKind(e.target.value)}>
          {options(source).map(([value, label]) => <option key={value} value={value}>{custom && value==="text_changed" ? "Whole page changes" : label}</option>)}
        </select>
        {kind === "text_changed" && <small>The first check saves a baseline. Later checks show what changed.
          {custom && " Compare text, links, image references, controls and published offers on this page, or supply a public JSON URL. Linked pages are separate monitors."}</small>}
        {kind === "text_changed" && source.condition_kinds.includes("numeric_threshold") &&
          <label className="repeat"><input type="checkbox" checked={includeProduct} onChange={e=>setIncludeProduct(e.target.checked)}/>
            Include published price and stock changes when available</label>}
        {(kind === "result_declared" || kind === "admission_open") && <>
          <label htmlFor="notice-exam">Exam or programme</label>
          <input id="notice-exam" maxLength={100} value={exam} placeholder="e.g. JEE Main, Class XII or CUET UG"
            onChange={e => setExam(e.target.value)}/>
          <div className="notice-filters">
            <div><label htmlFor="notice-year">Year</label>
              <input type="number" id="notice-year" min={1900} max={2199} placeholder="Any year" value={year}
                onChange={e => setYear(e.target.value)}/></div>
            <div><label htmlFor="notice-session">Session</label>
              <input type="number" id="notice-session" min={1} max={99} placeholder="Any session" value={session}
                onChange={e => setSession(e.target.value)}/></div>
          </div>
          <small>All filters are optional. Each one you enter must appear in the same notice.</small>
        </>}
        {kind === "keyword_appears" && <>
          <label htmlFor="watch-keyword">Keyword or phrase</label>
          <input type="text" id="watch-keyword" required value={keyword} placeholder="e.g. Results declared"
            onChange={e => setKeyword(e.target.value)}/>
          <small>Try “Results declared” or “Admissions open”. Matches the phrase regardless of case. Verify announcements with the publisher.</small>
        </>}
        {kind === "numeric_threshold" && <>
          <label htmlFor="operator">Price comparison</label>
          <select id="operator" value={operator} onChange={e => setOperator(e.target.value)}>
            <option value="lt">Below</option><option value="lte">At or below</option>
            <option value="gt">Above</option><option value="gte">At or above</option>
          </select>
          <label htmlFor="target">Target price</label>
          <div className="frequency">
            <input id="target" type="number" min="0" max="999999999999999" step="any" required value={threshold} onChange={e => setThreshold(e.target.value)}/>
            <input aria-label="Currency code" required pattern="[A-Za-z]{3}" maxLength={3} value={currency} onChange={e => setCurrency(e.target.value.toUpperCase())}/>
          </div>
          <label className="repeat"><input type="checkbox" checked={requireStock} onChange={e => setRequireStock(e.target.checked)}/>Only when in stock</label>
        </>}
        {kind === "stock" && <>
          <label htmlFor="availability">Notify when</label>
          <select id="availability" value={String(stock)} onChange={e => setStock(e.target.value === "true")}>
            <option value="true">In stock</option><option value="false">Out of stock</option>
          </select>
        </>}
        {(kind === "stock" || kind === "numeric_threshold") && <>
          <small>Requires one product with a single structured offer (JSON-LD). Missing or ambiguous data won’t trigger an alert.</small>
          <label className="repeat"><input type="checkbox" checked={initial} onChange={e => setInitial(e.target.checked)}/>Alert if the first check already matches</label>
        </>}
        <label htmlFor="watch-amount">Check every</label>
        <div className="frequency">
          <input id="watch-amount" type="number" required step="1" min={Math.ceil(source.minimum_interval_seconds / unit)}
            max={Math.floor(2147483647 / unit)} value={amount} onChange={e => setAmount(e.target.value)}/>
          <select aria-label="Interval unit" value={unit} onChange={e => setUnit(Number(e.target.value))}>
            {units.map(([size, name]) => <option key={size} value={size}>{name}{Number(amount) === 1 ? "" : "s"}</option>)}
          </select>
        </div>
        <small>Fastest allowed for this source · {interval(source.minimum_interval_seconds)}</small>
        <label className="repeat"><input type="checkbox" checked={rearm} onChange={e => setRearm(e.target.checked)}/>
          Alert again on future matches</label>
      </fieldset>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="actions">
        <button className="outline" type="button" disabled={busy} onClick={() => {
          if (!preview || uncertain) close()
          else { setPreview(undefined); setError("") }
        }}>{uncertain ? "Close window" : preview ? "Edit rule" : "Cancel"}</button>
        {!uncertain && <button className="primary" type="submit" disabled={busy}>
          {busy ? "Please wait…" : preview ? existing ? "Save changes" : "Create watch" : "Preview rule"}
          {preview ? <Check size={17}/> : <ArrowRight size={17}/>}
        </button>}
      </div>
    </form>}
  </dialog>
}
