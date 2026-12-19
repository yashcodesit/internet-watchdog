import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { createRoot } from "react-dom/client"
import { ArrowLeft, ArrowRight, Eye, EyeOff, LockKeyhole, Mail, Radar } from "lucide-react"
import "@fontsource-variable/manrope/index.css"
import { api, ApiError, type Account } from "./api"
import { Dashboard } from "./Dashboard"
import { Landing } from "./Landing"
import "./style.css"
import "./design.css"
import "./landing.css"

const homeTitle = document.title

function Brand({dashboard = false}:{dashboard?: boolean}) {
  return <button className="brand" onClick={()=>{location.hash=dashboard?"dashboard":"home"}} aria-label="Internet Watchdog home"><Radar size={32} aria-hidden />Internet Watchdog</button>
}

function PasswordField({ register, confirm = false, busy }: { register: boolean; confirm?: boolean; busy: boolean }) {
  const [visible, setVisible] = useState(false)
  const name = confirm ? "confirmPassword" : "password"
  return <>
    <label htmlFor={name}>{confirm ? "Confirm password" : "Password"}</label>
    <div className="field"><LockKeyhole aria-hidden size={19}/>
      <input id={name} name={name} type={visible ? "text" : "password"} required disabled={busy}
        placeholder={confirm ? "Re-enter your password" : "Enter your password"}
        aria-describedby={register && !confirm ? "password-hint" : undefined}
        autoComplete={register ? "new-password" : "current-password"}/>
      <button type="button" className="eye" onClick={() => setVisible(!visible)}
        aria-label={(visible ? "Hide " : "Show ") + (confirm ? "password confirmation" : "password")}>
        {visible ? <EyeOff size={19}/> : <Eye size={19}/>}
      </button>
    </div>
    {register && !confirm && <small id="password-hint">Use 8 to 20 characters.</small>}
  </>
}

function Access({ onLogin, notice, register }: { onLogin: (user: Account) => void; notice: string; register:boolean }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(notice)
  const [email, setEmail] = useState("")

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy) return
    const fields = new FormData(e.currentTarget)
    const password = String(fields.get("password") ?? "")
    if (register) {
      // Match the API's Unicode character count without truncating pasted passwords.
      const length = Array.from(password).length
      if (length < 8 || length > 20) {
        setError("Your password must be 8 to 20 characters long.")
        document.getElementById("password")?.focus()
        return
      }
      if (password !== fields.get("confirmPassword")) {
        setError("Passwords don’t match. Re-enter your password to confirm it.")
        document.getElementById("confirmPassword")?.focus()
        return
      }
    }
    const credentials = { email: email.trim(), password }
    setBusy(true)
    setError("")
    let created = false
    try {
      if (register) {
        await api("/auth/register", credentials)
        created = true
      }
      onLogin(await api<Account>("/auth/login", credentials))
    } catch (err) {
      if (created) location.hash="login"
      setError((created ? "Account created. Sign in to continue. " : "") +
        (err instanceof ApiError ? err.message : "Please try again."))
    } finally {
      setBusy(false)
    }
  }

  return <main className="access">
    <div className="access-top">
      <Brand />
      <button onClick={()=>{location.hash="home"}}><ArrowLeft size={16}/>Back home</button>
    </div>
    <section className="form-area">
      <form onSubmit={submit} onInput={() => setError("")}>
        <h1>{register ? "Create your account" : "Welcome back"}</h1>
        <p>{register ? "Save searches and get alerts when pages change." : "Sign in to your dashboard."}</p>
        <label htmlFor="email">Email address</label>
        <div className="field"><Mail aria-hidden size={19}/>
          <input id="email" type="email" autoComplete="username" placeholder="you@example.com"
            value={email} onChange={e => setEmail(e.target.value)} required disabled={busy}/>
        </div>
        <PasswordField key={String(register)} register={register} busy={busy}/>
        {register && <PasswordField register confirm busy={busy}/>}
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy} type="submit">
          {busy ? "Please wait…" : register ? "Create account" : "Sign in"} <ArrowRight size={19}/>
        </button>
        <div className="switch">{register ? "Already have an account?" : "New to Internet Watchdog?"}{" "}
          <button type="button" disabled={busy} onClick={() => {
            location.hash=register ? "login" : "register"; setError("")
          }}>{register ? "Sign in" : "Create account"}</button>
        </div>
      </form>
    </section>
  </main>
}

const publicPages = ["", "home", "features", "how", "faq"]
const privatePages = ["dashboard", "monitors", "searches"]
const sessions = typeof BroadcastChannel === "function" ? new BroadcastChannel("watchdog-session") : null

function App() {
  const [user, setUser] = useState<Account | null>()
  const [page,setPage]=useState(location.hash.slice(1))
  const [notice, setNotice] = useState("")
  const [failed, setFailed] = useState(false)
  const revision = useRef(0)

  const checkSession = useCallback(async () => {
    const request = ++revision.current
    try {
      const account = await api<Account>("/auth/me")
      if (request !== revision.current) return
      setFailed(false)
      setUser(account)
    } catch (err) {
      if (request !== revision.current) return
      if (err instanceof ApiError && err.status === 401) {
        setFailed(false)
        setUser(null)
      } else {
        setFailed(true)
      }
    }
  }, [])

  const signedOut = useCallback((message = "") => {
    revision.current++
    setNotice(message)
    location.replace("#login")
    if (message) {
      setUser(undefined)
      void checkSession()
    } else {
      setUser(null)
      sessions?.postMessage("changed")
    }
  }, [checkSession])

  useEffect(() => {
    function navigate() {
      setPage(location.hash.slice(1))
      if (!["features","how","faq"].includes(location.hash.slice(1))) window.scrollTo(0,0)
    }
    function restore(event: PageTransitionEvent) {
      if (event.persisted) {
        navigate()
        setUser(undefined)
        void checkSession()
      }
    }
    function changed() {
      setUser(undefined)
      setNotice("")
      void checkSession()
    }
    window.addEventListener("hashchange",navigate)
    window.addEventListener("pageshow",restore)
    sessions?.addEventListener("message",changed)
    void checkSession()
    return () => {
      window.removeEventListener("hashchange",navigate)
      window.removeEventListener("pageshow",restore)
      sessions?.removeEventListener("message",changed)
    }
  }, [checkSession])

  useEffect(() => {
    if (user !== null) return
    const refresh = () => { if (!document.hidden) void checkSession() }
    window.addEventListener("focus",refresh)
    document.addEventListener("visibilitychange",refresh)
    return () => {
      window.removeEventListener("focus",refresh)
      document.removeEventListener("visibilitychange",refresh)
    }
  }, [user,checkSession])

  const view = page==="monitors" || page==="searches" ? page : "dashboard"
  const home = user === null && publicPages.includes(page)
  useEffect(()=>{
    if (user === undefined || failed) return
    const route = user && !privatePages.includes(page) ? "dashboard"
      : !user && privatePages.includes(page) ? "login" : page
    if (location.pathname !== "/" || page !== route) {
      history.replaceState(null, "", "/" + location.search + (route ? "#" + route : ""))
      if (page !== route) window.dispatchEvent(new Event("hashchange"))
    }
    const title = user ? {dashboard:"Dashboard",monitors:"Monitors",searches:"Search history"}[view]
      : page==="register" ? "Create account" : "Sign in"
    document.title=home ? homeTitle : title+" · Internet Watchdog"
    if (home && page) document.getElementById(page)?.scrollIntoView()
  },[page,home,user,view,failed])

  if (failed) return <main className="loading"><div role="alert">Couldn’t verify your session.
    <button onClick={()=>void checkSession()}>Try again</button></div></main>
  if (user === undefined) return <main className="loading" role="status">Checking your session…</main>
  if (home) return <Landing/>
  if (!user) return <Access register={page==="register"} onLogin={account=>{
    revision.current++
    setFailed(false)
    setUser(account)
    setNotice("")
    sessions?.postMessage("changed")
  }} notice={notice}/>
  return <Dashboard key={user.id} view={view} account={user} brand={<Brand dashboard/>} signedOut={signedOut}/>
}

createRoot(document.getElementById("root")!).render(<App />)
