import { useState } from "react"
import { ArrowRight, Bell, ChevronDown, FileText, Globe2, History, PackageCheck, Radar, ShoppingBag, TrendingDown } from "lucide-react"

const examples = [
  {label:"Price", icon:TrendingDown, title:"Galaxy S25 · 256 GB", before:"₹79,999", after:"₹74,999", note:"Below your ₹75,000 target"},
  {label:"Website", icon:FileText, title:"Admissions deadline", before:"20 June", after:"27 June", note:"Applications extended by a week"},
  {label:"Stock", icon:PackageCheck, title:"Wireless headphones", before:"Sold out", after:"In stock", note:"Available to order again"},
]

const features = [
  {icon:Globe2, title:"Website monitoring", text:"Follow a public page for new notices, revised deadlines and other updates."},
  {icon:ShoppingBag, title:"Price tracking", text:"Compare product listings and set a target price for the store you choose."},
  {icon:History, title:"Change history", text:"See when a page was checked and compare new information with the previous check."},
]

const questions = [
  ["Which websites can I monitor?", "You can monitor public HTTPS pages you have permission to check. Pages that require a login, block automated access or load their content only through JavaScript may not return a reading."],
  ["How often are websites checked?", "Choose an interval when you create a monitor. Custom websites start at 15 minutes. The dashboard shows your last check and the next estimated check time."],
  ["How do I track a product price?", "Search for a product or paste a store link and enter your budget. When a price is available, compare it with your target. You can open the listing to buy or track an above-budget item for a future drop."],
  ["Where can I see what changed?", "Open Monitors in your dashboard and select a page. The first successful check sets a baseline. Later checks compare against it and record matching changes in the event history."],
]

export function Landing({signedIn = false}:{signedIn?:boolean}) {
  const [index,select] = useState(0)
  const sample=examples[index]
  const Icon=sample.icon
  const start=()=>{ location.hash=signedIn?"dashboard":"register" }
  return <div className="shore">
    <header><nav className="bounds" aria-label="Main">
      <a className="brand" href="#home"><Radar size={33} aria-hidden/>Internet Watchdog</a>
      <div className="links"><a href="#features">Features</a><a href="#how">How it works</a><a href="#faq">FAQ</a></div>
      <div className="actions">
        {!signedIn && <button onClick={()=>{location.hash="login"}}>Sign in</button>}
        <button className="go" onClick={start}>{signedIn?"Dashboard":"Create account"}<ArrowRight size={16}/></button>
      </div>
    </nav></header>
    <main>
      <section className="panorama">
        <div className="bounds intro">
          <div className="copy">
            <div className="eyebrow"><span/>Website &amp; price monitoring</div>
            <h1>Know when<br/>the web <em>changes.</em></h1>
            <p>Track website updates, price drops and restocks. See exactly what changed without refreshing the page yourself.</p>
            <div className="actions">
              <button className="go" onClick={()=>{location.hash=signedIn?"dashboard":"login"}}>{signedIn?"Open dashboard":"Get started"}<ArrowRight size={19}/></button>
              <a href="#how">How it works<ChevronDown size={17}/></a>
            </div>
          </div>
          <section className="preview" aria-label="Example alerts">
            <div className="switcher"><span><Bell size={15}/>Example alert</span>
              <div>{examples.map(({label},i)=><button key={label} aria-pressed={index===i} onClick={()=>select(i)}>{label}</button>)}</div>
            </div>
            <div className="report" aria-live="polite">
              <Icon size={44}/>
              <div><h2>{sample.title}</h2>
                <div className="prices"><del>{sample.before}</del><ArrowRight size={16}/><strong>{sample.after}</strong></div>
                <p>{sample.note}</p>
              </div>
            </div>
          </section>
        </div>
      </section>
      <section id="features" aria-label="Features" className="bounds trio">
        {features.map(({icon:Symbol,title,text})=><article key={title}><Symbol size={48}/><div><h2>{title}</h2><p>{text}</p></div></article>)}
      </section>
      <section id="how"><div className="bounds split">
        <div><h2>How it works</h2><p>Start with a page you already check.</p></div>
        <ol>
          <li><b>Paste a link</b><p>Use a public website URL or find a product by name.</p></li>
          <li><b>Choose what to track</b><p>Watch the whole page, a keyword or a price. Set how often to check.</p></li>
          <li><b>Review your updates</b><p>Open your dashboard to see new events and previous readings.</p></li>
        </ol>
      </div></section>
      <section className="bounds split" id="faq">
        <h2>Frequently asked questions</h2>
        <div>{questions.map(([q,a])=><details key={q}><summary>{q}<ChevronDown size={20}/></summary><p>{a}</p></details>)}</div>
      </section>
    </main>
    <footer><div className="bounds"><a className="brand" href="#home"><Radar size={28}/>Internet Watchdog</a><button onClick={start}>{signedIn?"Dashboard":"Start monitoring"}<ArrowRight size={17}/></button></div></footer>
  </div>
}
