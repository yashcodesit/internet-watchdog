import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowRight, Check, Clock3, Globe2, Radar, X } from "lucide-react"
import { api, ApiError, type Account, type Preview, type Source, type Watch, type WatchDraft } from "./api"
import { interval, units } from "./interval"

const rules = [
  ["keyword_appears", "A keyword appears"],
  ["text_changed", "Text changes"],
] as const

function options(source: Source) {
  return rules.filter(([kind]) => source.condition_kinds.includes(kind))
}

type Props = {
  existing?: Watch
  accountId: string
  sources: Source[]
  close: () => void
  saved: (watch: Watch) => void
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
        : "The title or text changes."}</dd>
      <dt><Clock3 size={16}/>Check interval</dt>
      <dd>{interval(preview.interval_seconds)}</dd>
    </dl>
    <p>{editing ? "Changing the rule resets comparisons and keeps past events." : "The first check sets a baseline."} {alert_policy.rearm
      ? "You’ll be alerted each time the rule matches a new change."
      : "You’ll be alerted only on the first match per item."}</p>
  </div>
}

export function CreateWatch({ accountId, sources, close, saved, signedOut, existing }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const available = sources.filter(s => options(s).length > 0)
  const [sourceId, setSourceId] = useState(existing?.source_id ?? available[0]?.id)
  const source = available.find(s => s.id === sourceId)
  const [kind, setKind] = useState(existing?.condition.kind ?? (source ? options(source)[0][0] : ""))
  const [keyword, setKeyword] = useState(existing?.condition.keyword ?? "")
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
    if (!next.condition_kinds.includes(kind)) setKind(options(next)[0][0])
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
        saved(existing ? await api<Watch>("/watches/" + existing.id, fields, "PATCH")
          : await api<Watch>("/watches", { source_id, ...fields }))
      } else {
        const draft: WatchDraft = {
          source_id: source.id,
          condition: kind === "keyword_appears" ? { kind, keyword: keyword.trim() } : { kind: "text_changed" },
          interval_seconds: Number(amount) * unit,
          alert_policy: { rearm, alert_initial: existing?.alert_policy.alert_initial ?? false },
        }
        setPreview(await api<Preview>("/watches/preview", draft))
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
      <h2 id="watch-title" ref={title} tabIndex={-1}>{preview ? "Review watch" : existing ? "Edit watch" : "New watch"}</h2>
      <button type="button" aria-label="Close" disabled={busy} onClick={close}><X size={20}/></button>
    </div>
    {!source ? <div className="empty">
      <Globe2 size={36}/>
      <h3>No supported sources yet</h3>
      <p>Only reviewed public sources can be monitored. Refresh the dashboard after a source is added.</p>
      <button onClick={close}>Back to dashboard</button>
    </div> : <form onSubmit={submit} onChange={() => setError("")}>
      {preview ? <Review preview={preview} editing={!!existing}/> : <fieldset disabled={busy}>
        <label htmlFor="watch-source">Source</label>
        <select id="watch-source" disabled={!!existing} value={source.id} onChange={e => selectSource(e.target.value)}>
          {available.map(s => <option key={s.id} value={s.id}>{s.canonical_url}</option>)}
        </select>
        <label htmlFor="watch-kind">Alert when</label>
        <select id="watch-kind" value={kind} onChange={e => setKind(e.target.value)}>
          {options(source).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        {kind === "keyword_appears" && <>
          <label htmlFor="watch-keyword">Keyword or phrase</label>
          <input type="text" id="watch-keyword" required value={keyword} placeholder="e.g. Results declared"
            onChange={e => setKeyword(e.target.value)}/>
          <small>Matches the title or text regardless of capitalization.</small>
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
