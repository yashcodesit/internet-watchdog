import {useState, type ReactNode} from "react"
import {ArrowRight, Bell, Clock3, Globe2, PackageCheck, TrendingDown, FileText} from "lucide-react"

const examples = [
  {label:"Price", icon:TrendingDown, title:"Galaxy S25 · 256 GB", before:"₹79,999", after:"₹74,999", note:"Below your ₹75,000 target"},
  {label:"Website", icon:FileText, title:"Admissions deadline", before:"20 June", after:"27 June", note:"The application window was extended"},
  {label:"Stock", icon:PackageCheck, title:"Wireless headphones", before:"Sold out", after:"In stock", note:"Available to order again"},
]

export function Landing({brand,signedIn}:{brand:ReactNode;signedIn:boolean}) {
  const [index,select] = useState(0)
  const sample=examples[index]
  const Icon=sample.icon
  return <main className="landing">
    <section className="night">
      <div className="wrap">
        <nav aria-label="Home">{brand}
          <div className="welcome-actions">
            {!signedIn && <button onClick={()=>{location.hash="login"}}>Sign in</button>}
            <button className="light-button" onClick={()=>{location.hash=signedIn?"dashboard":"register"}}>
              {signedIn?"Dashboard":"Create account"}<ArrowRight size={16}/>
            </button>
          </div>
        </nav>
        <div className="hero">
          <div className="pitch">
            <h1>Know when<br/>the web <em>changes.</em></h1>
            <p>Track price drops, new announcements and restocks. Get an alert that shows exactly what changed.</p>
            <button className="light-button" onClick={()=>{location.hash=signedIn?"dashboard":"login"}}>
              {signedIn?"Open dashboard":"Get started"}<ArrowRight size={19}/>
            </button>
          </div>
          <section className="sample" aria-label="Example alerts">
            <div className="sample-head"><span><Bell size={15}/>Example alert</span>
              <div>{examples.map(({label},i)=><button key={label} aria-pressed={index===i} onClick={()=>select(i)}>{label}</button>)}</div>
            </div>
            <div className="sample-report" aria-live="polite">
              <span><Icon size={23}/></span>
              <div><h2>{sample.title}</h2><div className="delta"><del>{sample.before}</del><ArrowRight size={17}/><b>{sample.after}</b></div>
                <p>{sample.note}</p></div>
            </div>
          </section>
        </div>
      </div>
    </section>
    <section className="wrap tour" aria-label="How it works">
      <div><Globe2/><h2>Choose a page</h2><p>Paste a public link or find a product by name or image.</p></div>
      <div><Clock3/><h2>Set a schedule</h2><p>Choose how often to check and which updates matter to you.</p></div>
      <div><Bell/><h2>See what changed</h2><p>Review updates in your dashboard or connect email alerts.</p></div>
    </section>
  </main>
}
