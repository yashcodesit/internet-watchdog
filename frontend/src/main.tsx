import { useCallback, useEffect, useState, type FormEvent } from "react"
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

function Brand() {
  return <button className="brand" onClick={()=>{location.hash="home"}} aria-label="Internet Watchdog home"><Radar size={32} aria-hidden />Internet Watchdog</button>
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

function App() {
  const [user, setUser] = useState<Account | null>()
  const [page,setPage]=useState(location.hash.slice(1))
  const [notice, setNotice] = useState("")
  const signedOut = useCallback((message = "") => {
    setUser(null)
    setNotice(message)
    location.replace("#login")
  }, [])

  useEffect(() => {
    function navigate() {
      setPage(location.hash.slice(1))
      if (!["features","how","faq"].includes(location.hash.slice(1))) window.scrollTo(0,0)
    }
    window.addEventListener("hashchange",navigate)
    api<Account>("/auth/me").then(setUser).catch(err => {
      if(err.status===401) setUser(null)
      else if (location.hash && !["#home","#features","#how","#faq"].includes(location.hash)) signedOut(err.message)
      else setUser(null)
    })
    return ()=>window.removeEventListener("hashchange",navigate)
  }, [signedOut])

  const view = page==="monitors" || page==="searches" ? page : "dashboard"
  const home = ["home","features","how","faq"].includes(page) || (!user && !page)
  useEffect(()=>{
    const title = home ? "Home" : user ? {dashboard:"Dashboard",monitors:"Monitors",searches:"Search history"}[view]
      : page==="register" ? "Create account" : "Sign in"
    document.title=home ? homeTitle : title+" · Internet Watchdog"
    if (home && page) document.getElementById(page)?.scrollIntoView()
  },[page,home,user,view])
  if (home) return <Landing signedIn={!!user}/>
  if (user === undefined) return <main className="loading" role="status">Checking your session…</main>
  if (!user) return <Access register={page==="register"} onLogin={account=>{
    setUser(account)
    setNotice("")
    location.replace("#dashboard")
  }} notice={notice}/>
  return <Dashboard view={view} account={user} brand={<Brand/>} signedOut={signedOut}/>
}

createRoot(document.getElementById("root")!).render(<App />)
