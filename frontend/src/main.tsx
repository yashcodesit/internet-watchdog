import { useCallback, useEffect, useState, type FormEvent } from "react"
import { createRoot } from "react-dom/client"
import { ArrowRight, Eye, EyeOff, LockKeyhole, Mail, Radar } from "lucide-react"
import "@fontsource-variable/manrope/index.css"
import { api, ApiError, type Account } from "./api"
import { Dashboard } from "./Dashboard"
import "./style.css"

function Brand() {
  return <div className="brand"><Radar size={32} aria-hidden />Internet Watchdog</div>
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

function Access({ onLogin, notice }: { onLogin: (user: Account) => void; notice: string }) {
  const [register, setRegister] = useState(false)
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
      if (created) setRegister(false)
      setError((created ? "Account created. Sign in to continue. " : "") +
        (err instanceof ApiError ? err.message : "Please try again."))
    } finally {
      setBusy(false)
    }
  }

  return <main className="access">
    <section className="coast">
      <Brand />
      <div className="intro">
        <h1>Keep watch.<br /><span>Stay ahead.</span></h1>
        <p>Track the pages that matter to you and get notified when something changes.</p>
      </div>
    </section>
    <section className="form-area">
      <form onSubmit={submit} onInput={() => setError("")}>
        <h2>{register ? "Create your account" : "Welcome back"}</h2>
        <p>{register ? "Start monitoring the web in one place." : "Sign in to manage your watches."}</p>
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
            setRegister(!register); setError("")
          }}>{register ? "Sign in" : "Create account"}</button>
        </div>
      </form>
    </section>
  </main>
}

function App() {
  const [user, setUser] = useState<Account | null>()
  const [notice, setNotice] = useState("")
  const signedOut = useCallback((message = "") => {
    setUser(null)
    setNotice(message)
  }, [])

  useEffect(() => {
    api<Account>("/auth/me").then(setUser).catch(err =>
      signedOut(err.status === 401 ? "" : err.message))
  }, [signedOut])

  if (user === undefined) return <main className="loading" role="status">Checking your session…</main>
  if (!user) return <Access onLogin={setUser} notice={notice}/>
  return <Dashboard account={user} brand={<Brand/>} signedOut={signedOut}/>
}

createRoot(document.getElementById("root")!).render(<App />)
