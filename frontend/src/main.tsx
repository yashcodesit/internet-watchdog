import { useEffect, useState } from "react"
import { createRoot } from "react-dom/client"
import "./style.css"

function App() {
  const [status, setStatus] = useState("Connecting to the local API…")

  useEffect(() => {
    fetch("/api/")
      .then(response => {
        if (!response.ok) throw new Error()
        return response.json()
      })
      .then(api => setStatus(`${api.name} API v${api.version} connected`))
      .catch(() => setStatus("Start the API on port 8000, then refresh this page."))
  }, [])

  return (
    <main className="grid min-h-screen place-items-center bg-slate-950 px-6 text-slate-50">
      <section className="w-full max-w-xl">
        <svg aria-hidden="true" viewBox="0 0 64 64" className="mb-8 size-16 text-teal-300" fill="none" stroke="currentColor" strokeWidth="3">
          <circle cx="32" cy="32" r="29" />
          <circle cx="32" cy="32" r="17" />
          <path d="M32 32 52 11" />
          <circle cx="21" cy="40" r="4" fill="currentColor" />
        </svg>
        <h1 className="text-5xl font-semibold tracking-tight">Internet Watchdog</h1>
        <p className="mt-4 text-xl text-slate-300">Stop searching. Let the internet come to you.</p>
        <p role="status" className="mt-10 border-t border-slate-800 pt-5 font-mono text-sm text-teal-300">{status}</p>
      </section>
    </main>
  )
}

createRoot(document.getElementById("root")!).render(<App />)
