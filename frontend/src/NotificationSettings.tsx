import { useEffect, useRef, useState, type FormEvent } from "react"
import { ArrowUpRight, CheckCircle2, ChevronDown, Mail, Send, X } from "lucide-react"
import { api, ApiError, type Account } from "./api"

type Kind = "email" | "telegram"
type Channel = {
  id: string
  channel_type: Kind
  destination: string
  enabled: boolean
  verified_at: string | null
}
type Link = { start_url: string | null; expires_in: number }
type Props = { account: Account; signedOut: (message: string) => void; close: () => void }

function description(err: unknown, kind?: Kind) {
  if (!(err instanceof ApiError)) return "Something went wrong. Please try again."
  if (err.status === 400) return "That code is incorrect or has expired. Paste the latest code or request a new one."
  if (err.status === 404) return "This channel has changed. Close settings and reopen it to refresh."
  if (err.status === 502 && kind === "email") return "We couldn’t send the email. Try again later or ask the administrator to check email delivery."
  if (err.status === 503 && kind) return "This service is unavailable. Ask the administrator to check the notification settings."
  return err.message
}

function Verification({ kind, link, busy, verify, resend, cancel }: {
  kind: Kind; link: Link; busy: boolean; verify: (code: string) => void; resend: () => void; cancel: () => void
}) {
  const [code, setCode] = useState("")
  const [expired, setExpired] = useState(false)
  useEffect(() => {
    const timer = window.setTimeout(() => setExpired(true), link.expires_in * 1000)
    return () => window.clearTimeout(timer)
  }, [link])

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!busy && !expired && code.trim()) verify(code.trim())
  }

  return <form className="verification" onSubmit={submit}>
    {expired ? <p role="alert">This code has expired. Request a new one to continue.</p> : <>
      {kind === "email" ? <p>Check your inbox and spam folder for a verification code.</p> : <>
        <a href={link.start_url!} target="_blank" rel="noreferrer">Open Telegram <ArrowUpRight size={15}/></a>
        <p>Press Start in the private bot chat, then paste the code here.</p>
      </>}
      <label htmlFor="proof">Verification code</label>
      <input id="proof" type="text" autoComplete="one-time-code" autoCapitalize="none" spellCheck={false}
        placeholder="Paste your code" value={code} required maxLength={128} disabled={busy}
        onChange={e => setCode(e.target.value)}/>
      <small>Valid for {Math.ceil(link.expires_in / 60)} minutes. Keep this code private.</small>
      <button type="submit" className="primary" disabled={busy || !code.trim()}>
        {kind === "email" ? "Verify email" : "Verify Telegram"}
      </button>
    </>}
    <div className="channel-actions">
      <button type="button" disabled={busy} onClick={resend}>{kind === "email" ? "Resend code" : "Get new link"}</button>
      <button type="button" disabled={busy} onClick={cancel}>Cancel</button>
    </div>
  </form>
}

export function NotificationSettings({ account, signedOut, close }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [channels, setChannels] = useState<Channel[]>([])
  const [available, setAvailable] = useState<Record<Kind, boolean>>()
  const [expanded, setExpanded] = useState(false)
  const [challenge, setChallenge] = useState<{kind: Kind; link: Link; generation: number}>()
  const [removing, setRemoving] = useState<string>()
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")

  function reset() {
    setChallenge(undefined)
    setRemoving(undefined)
    setError("")
    setNotice("")
  }

  async function run(action: () => Promise<void>, kind?: Kind) {
    setBusy(true)
    setError("")
    setNotice("")
    try {
      const current = await api<Account>("/auth/me")
      if (current.id !== account.id) {
        signedOut("Account changed in another tab. Sign in again.")
        return
      }
      await action()
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) signedOut("Session expired. Sign in again.")
      else setError(description(err, kind))
    } finally {
      setBusy(false)
    }
  }

  function load() {
    return run(async () => {
      const [rows, providers] = await Promise.all([
        api<Channel[]>("/channels"), api<Record<Kind, boolean>>("/channels/availability"),
      ])
      setChannels(rows)
      setAvailable(providers)
      setExpanded(rows.some(row => row.channel_type === "telegram"))
    })
  }

  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    void load()
    return () => element.close()
  }, [])

  function start(kind: Kind) {
    void run(async () => {
      const link = await api<Link>("/channels", { channel_type: kind })
      if (kind === "telegram" && !link.start_url?.startsWith("https://t.me/")) throw new Error()
      setChallenge(previous => ({ kind, link, generation: (previous?.generation ?? 0) + 1 }))
    }, kind)
  }

  function update(row: Channel) {
    setChannels(prev => [row, ...prev.filter(c => c.id !== row.id)])
    setNotice((row.channel_type === "email" ? "Email" : "Telegram") + (row.enabled ? " alerts enabled." : " alerts turned off."))
  }

  function verify(kind: Kind, code: string) {
    void run(async () => {
      update(await api<Channel>("/channels/verify", {channel_type: kind, code}))
      setChallenge(undefined)
    }, kind)
  }

  function remove(row: Channel) {
    void run(async () => {
      await api("/channels/" + row.id, undefined, "DELETE")
      setChannels(prev => prev.filter(c => c.id !== row.id))
      setRemoving(undefined)
      setNotice(row.channel_type === "email" ? "Email disconnected." : "Telegram disconnected.")
    }, row.channel_type)
  }

  function channelBody(kind: Kind) {
    const email = kind === "email"
    const rows = channels.filter(c => c.channel_type === kind)
    const configured = available?.[kind]
    const locked = busy || !!challenge || !!removing
    return <>
      {email && <p className="address">{account.email}</p>}
      {!configured && <p className="unavailable">{email
        ? "Email delivery is unavailable. Your alerts are saved in the dashboard inbox."
        : "Telegram isn’t configured. Your dashboard alerts are still available."}</p>}
      {rows.map(row => <div className="destination" key={row.id}>
        {(!email || row.destination !== account.email) && <p className="address">{email ? row.destination : "Private chat " + row.destination}</p>}
        {removing === row.id ? <>
          <p>Disconnect {email ? "email" : "this chat"}? Queued alerts for this destination will be removed.</p>
          <div className="channel-actions">
            <button disabled={busy} className="remove" onClick={() => remove(row)}>Confirm disconnect</button>
            <button disabled={busy} onClick={reset}>Cancel</button>
          </div>
        </> : <div className="channel-actions">
          {row.verified_at ? <button className="toggle" role="switch" aria-checked={row.enabled}
            aria-label={email ? "Email alerts" : "Telegram alerts for " + row.destination}
            disabled={locked || (!configured && !row.enabled)}
            onClick={() => run(async () => update(await api<Channel>("/channels/" + row.id, {enabled: !row.enabled}, "PATCH")), kind)}>
            <span/>{row.enabled ? "Alerts on" : "Alerts off"}
          </button> : <span>Unverified</span>}
          <button disabled={locked} onClick={() => { reset(); setRemoving(row.id) }}>Disconnect</button>
        </div>}
      </div>)}
      {challenge?.kind === kind ? <Verification key={challenge.generation} kind={kind} link={challenge.link}
        busy={busy} verify={code => verify(kind, code)} resend={() => start(kind)} cancel={reset}/>
        : configured && (!email || !rows.some(c => c.verified_at && c.destination === account.email)) &&
          <button className={email ? "primary" : "outline"} disabled={locked} onClick={() => start(kind)}>
            {email ? "Send verification code" : rows.length ? "Link another chat" : "Connect Telegram"}
          </button>}
    </>
  }

  const chats = channels.filter(c => c.channel_type === "telegram")
  return <dialog className="composer settings-panel" ref={dialog} aria-labelledby="settings-title"
    onCancel={e => {e.preventDefault(); if (!busy) close()}}>
    <div className="heading">
      <h2 id="settings-title">Notification settings</h2>
      <button aria-label="Close settings" disabled={busy} onClick={close}><X size={20}/></button>
    </div>
    <p>In-app alerts are always on. Open the bell to see updates. Read status syncs across your devices.</p>
    {available && <>
      <section className="channel email-channel">
        <h3><Mail size={20}/>Email <span>{available.email ? "Primary" : "Unavailable"}</span></h3>
        {channelBody("email")}
      </section>
      <section className="channel">
        <button className="telegram-heading" disabled={busy || !!challenge || !!removing}
          aria-expanded={expanded} onClick={() => {reset(); setExpanded(!expanded)}}>
          <Send size={19}/>Telegram <span>{chats.length ? chats.length + " linked" : "Optional"}</span>
          <ChevronDown size={19}/>
        </button>
        {expanded && channelBody("telegram")}
      </section>
      {channels.length > 0 && <small>Turning off alerts cancels queued messages for that destination. Messages already sending may still arrive.</small>}
    </>}
    {busy && <p role="status">{available ? "Updating settings…" : "Loading settings…"}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {!available && !busy && <button className="outline" onClick={load}>Try again</button>}
    {notice && <p className="success" role="status"><CheckCircle2 size={17}/>{notice}</p>}
  </dialog>
}
