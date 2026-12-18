import { useEffect, useRef, useState } from "react"
import { ArrowUpRight, ChevronDown, Pause, Pencil, Play, RefreshCw, Trash2, X } from "lucide-react"
import { api, ApiError, comparisonLabels, type PageReport, rule, type Item, type Watch, type WatchDetails, type WatchEvent } from "./api"
import { CreateWatch } from "./CreateWatch"
import { interval } from "./interval"
import { PriceChart } from "./PriceChart"

const pageSize = 5
type Reading = { checked_at: string, message: string, report?: PageReport }
export type Verification = Reading & { condition: string }

function Comparison({report,manual}:{report:PageReport;manual?:string}) {
  return <section className={"page-report "+report.status} aria-live="polite">
    <small>{manual ? "Manual check · "+timestamp(manual) : "Latest scheduled check"}</small>
    <h3>{comparisonLabels[report.status]}</h3>
    {report.status==="baseline" ? <p>{manual ? "Waiting for the first scheduled reading." : "The next successful check will compare against this reading."}</p>
      : report.status==="failed" || report.status==="unknown" ? <p>Changes could not be verified. The previous reading is preserved.</p>
      : report.previous_at && <small>Compared with the scheduled reading from {timestamp(report.previous_at)}</small>}
    {!!report.changes.length && <ul>{report.changes.map((line,i)=><li key={i}>{line}</li>)}</ul>}
    {!!report.summary.length && <div><strong>Page summary</strong>{report.summary.map((part,i)=><p key={i}>{part}</p>)}</div>}
  </section>
}

function Countdown({ until }: { until: string }) {
  const [now, setNow] = useState(() => Date.now())
  const due = Date.parse(until)
  const seconds = Math.ceil((due - now) / 1000)
  const pending = seconds > 0
  useEffect(() => {
    if (!pending) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [pending])
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  return <small className="countdown" role="timer">{pending
    ? [hours && hours + "h", (hours || minutes) && minutes + "m", seconds % 60 + "s"].filter(Boolean).join(" ") + " left"
    : "Due now · Refresh for status"}</small>
}
const labels = {
  scheduled: "Scheduled", retrying: "Retry scheduled", checking: "Checking",
  unavailable: "Source unavailable", failed: "Checks stopped", paused: "Paused", unscheduled: "Not scheduled",
}
const dates = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" })
const times = new Intl.DateTimeFormat(undefined, { timeStyle: "medium" })

function timestamp(value: string) {
  const date = new Date(value)
  return <time dateTime={value} title={value}>{dates.format(date)} <span>{times.format(date)}</span></time>
}

function facts(item: Item) {
  return [item.title, item.text,
    item.value != null && [item.currency, item.value].filter(Boolean).join(" "),
    item.in_stock != null && (item.in_stock ? "In stock" : "Out of stock"),
  ].filter(Boolean).join(" · ")
}

function History({ rows }: { rows: WatchEvent[] }) {
  if (!rows.length) return <p>No matching events yet.</p>
  return <>{rows.slice(0, pageSize).map(({id, evidence}) =>
    <details key={id}>
      <summary>
        <span>{evidence.changes?.[0] ?? rule(evidence)}<small>{timestamp(evidence.observed_at)}</small></span>
        <ChevronDown size={17}/>
      </summary>
      {evidence.changes?.slice(1).map((change,i)=><p className="change-line" key={i}>{change}</p>)}
      {evidence.before && <p><b>Before</b> {evidence.previous_at && timestamp(evidence.previous_at)}<br/>{facts(evidence.before)}</p>}
      <p><b>After</b><br/>{facts(evidence.after)}</p>
      <a href={evidence.source_url} target="_blank" rel="noreferrer">View source <ArrowUpRight size={14}/></a>
    </details>
  )}</>
}

type Props = {
  recent: Verification[]
  remember: (result?: Verification) => void
  id: string
  accountId: string
  signedOut: (reason: string) => void
  changed: (watch: Watch) => void
  removed: () => void
  close: () => void
}

export function WatchPanel({ id, accountId, signedOut, changed, removed, close, recent, remember }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [data, setData] = useState<WatchDetails>()
  const [rows, setRows] = useState<WatchEvent[]>([])
  const [offset, setOffset] = useState(0)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState("")
  const [confirm, setConfirm] = useState(false)
  const [editing, setEditing] = useState(false)
  const [checking, setChecking] = useState(false)
  const condition = JSON.stringify(data?.watch.condition)
  const [verification, ...earlier] = recent.filter(result => result.condition === condition)
  const path = "/watches/" + id

  function report(err: unknown) {
    if (err instanceof ApiError && err.status === 401) signedOut("Session expired. Sign in again.")
    else setError(err instanceof ApiError ? err.message : "Couldn’t update this watch. Try refreshing.")
  }

  async function checkNow() {
    if (busy) return
    setBusy(true)
    setChecking(true)
    setError("")
    try {
      const result = await api<Reading>(path + "/check", {})
      remember({...result, condition})
    } catch (err) {
      report(err)
    } finally {
      setChecking(false)
      setBusy(false)
    }
  }

  async function load(start = 0) {
    setBusy(true)
    setError("")
    try {
      const [details, events] = await Promise.all([
        api<WatchDetails>(path + "/details"),
        api<WatchEvent[]>(path + "/events?limit=" + (pageSize + 1) + "&offset=" + start),
      ])
      setData(details)
      changed({...details.watch, stats:{count:details.check_count, checked_at:details.last_check_at, failed:!!details.last_error,comparison:details.latest_report?.status}})
      setRows(events)
      setOffset(start)
    } catch (err) {
      report(err)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    void load()
    return () => element.close()
  }, [id])

  async function update(action: "active" | "paused" | "delete") {
    if (busy) return
    setBusy(true)
    setError("")
    try {
      if (action === "delete") {
        await api(path, undefined, "DELETE")
        removed()
      } else {
        const watch = await api<Watch>(path, {status: action}, "PATCH")
        changed(watch)
        setData(undefined)
        await load()
      }
    } catch (err) {
      report(err)
    } finally {
      setBusy(false)
    }
  }

  const paused = data?.watch.status === "paused"
  return <dialog ref={dialog} className="composer watch-panel" aria-labelledby="detail-title"
    onCancel={e => {e.preventDefault(); if (!busy) { if (confirm) setConfirm(false); else close() }}}>
    <div className="heading">
      <h2 id="detail-title">{confirm ? "Delete watch?" : "Watch details"}</h2>
      <div className="actions">
        {!confirm && <button onClick={() => load()} disabled={busy} aria-label="Refresh details"><RefreshCw size={18}/></button>}
        <button onClick={close} disabled={busy} aria-label="Close details"><X size={20}/></button>
      </div>
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    {busy && !checking && <p role="status">Updating…</p>}
    {data && <>
      <section className="watch-summary">
        <h3>{rule(data.watch)}</h3>
        {data.source ? <a href={data.source.canonical_url} target="_blank" rel="noreferrer">
          {data.source.canonical_url} <ArrowUpRight size={14}/></a> : <p>Source unavailable</p>}
      </section>
      {confirm ? <>
        <p>This permanently removes the watch, its event history and queued notifications. Other watches are unaffected.</p>
        <div className="actions">
          <button className="outline" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
          <button className="primary danger" disabled={busy} onClick={() => update("delete")}>Confirm deletion</button>
        </div>
      </> : <>
        <dl className="schedule">
          <div><dt>Monitoring</dt><dd>{labels[data.state]}</dd></div>
          <div><dt>Interval</dt><dd>{interval(data.watch.interval_seconds)}</dd></div>
          <div><dt>Last check</dt><dd>{data.last_check_at ? timestamp(data.last_check_at) : "No checks yet"}</dd></div>
          <div><dt>Next check · estimate</dt><dd>{data.next_check_at ? <>{timestamp(data.next_check_at)}
            <Countdown key={data.next_check_at} until={data.next_check_at}/></>
            : data.state === "checking" ? "In progress" : "Not scheduled"}</dd></div>
          <div><dt>Total checks</dt><dd>{data.check_count?.toLocaleString() ?? "—"}</dd></div>
          <div><dt>Repeat alerts</dt><dd>{data.watch.alert_policy.rearm ? "Enabled" : "First match only per item"}</dd></div>
        </dl>
        {data.product_status && <p className="repeat-note">Last product check · {data.product_status}</p>}
        {data.watch.condition.kind === "numeric_threshold" && data.watch.condition.currency && data.watch.condition.threshold &&
          <PriceChart points={data.price_history ?? []} currency={data.watch.condition.currency} target={data.watch.condition.threshold}/>}
        {data.last_error && <p className="error">Last check failed ({data.last_error.replaceAll("_", " ")}).</p>}
        {data.state === "failed" && <p className="error">This source needs review before checks can restart.</p>}
        <p className="repeat-note">Times shown in {dates.resolvedOptions().timeZone}</p>
        {data.latest_report && <Comparison report={data.latest_report}/>}
        <div className="manual-check">
          <button className="primary" disabled={busy || !data.source || data.state === "failed"}
            onClick={checkNow}><RefreshCw size={16}/>{checking ? "Checking…" : "Check now"}</button>
          <span className="repeat-note">One-time check. No alerts or changes to your schedule or total.</span>
        </div>
        <div role="status" aria-live="polite">
          {verification?.report ? <Comparison report={verification.report} manual={verification.checked_at}/> : verification && <p className="verification"><strong>{verification.message}</strong><br/>
            Manual check · {timestamp(verification.checked_at)}</p>}
        </div>
        {verification && <div className="recent-checks">
          <details>
            <summary>Manual checks this session ({earlier.length + 1})</summary>
            <p>Up to five results. Reloading or signing out clears them.</p>
            {[verification, ...earlier].map((result, index) =>
              <p key={index}>{timestamp(result.checked_at)}<br/><strong>{result.message}</strong></p>)}
            <button className="details-link" disabled={busy} onClick={() => remember()}>Clear manual history</button>
          </details>
        </div>}
        <div className="controls">
          <button className="outline" disabled={busy || (paused && !data.source)}
            onClick={() => update(paused ? "active" : "paused")}>
            {paused ? <Play size={15}/> : <Pause size={15}/>}{paused ? "Resume" : "Pause"}</button>
          <button className="outline" disabled={busy || !data.source} onClick={() => setEditing(true)}>
            <Pencil size={15}/>Edit</button>
          <button className="outline remove" disabled={busy} onClick={() => setConfirm(true)}>
            <Trash2 size={15}/>Delete</button>
        </div>
        <section className="history">
          <h3>{data.watch.condition.kind==="text_changed" ? "What changed" : "Event history"}</h3>
          <History rows={rows}/>
          {(offset > 0 || rows.length > pageSize) && <div className="pagination">
            <button disabled={busy || offset === 0} onClick={() => load(offset-pageSize)}>Newer</button>
            <button disabled={busy || rows.length <= pageSize} onClick={() => load(offset+pageSize)}>Older</button>
          </div>}
        </section>
      </>}
      {editing && data.source && <CreateWatch existing={data.watch} sources={[data.source]}
        accountId={accountId} signedOut={signedOut} close={() => setEditing(false)}
        saved={watch => {
          setEditing(false)
          remember()
          changed(watch)
          setData(undefined)
          void load()
        }}/>}
    </>}
  </dialog>
}
