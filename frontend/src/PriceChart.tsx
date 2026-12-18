import { useState } from "react"

export type PricePoint = { at: string; price: string }

export function PriceChart({ points, currency, target }: {
  points: PricePoint[]; currency: string; target: string
}) {
  const [selected, select] = useState<number>()
  if (!points.length) return <p className="repeat-note">Price history starts with the first readable price.</p>
  const index = Math.min(selected ?? points.length - 1, points.length - 1)
  const prices = points.map(point => Number(point.price))
  const dates = points.map(point => Date.parse(point.at))
  const budget = Number(target)
  const low = Math.min(...prices), high = Math.max(...prices)
  const min = Math.min(low,budget), max = Math.max(high,budget)
  const span = dates[dates.length-1] - dates[0]
  const x = (i:number) => span ? 8 + 304 * (dates[i]-dates[0])/span : 160
  const y = (price:number) => max === min ? 50 : 88 - 76 * (price-min)/(max-min)
  const money = (price:number) => price.toLocaleString(undefined,{style:"currency",currency,minimumFractionDigits:0})
  const label = money(prices[index]) + " · " + new Date(dates[index]).toLocaleString()
  return <figure className="price-chart">
    <figcaption>Price history · {points.length} {points.length === 1 ? "reading" : "readings"}</figcaption>
    <div>{label}</div>
    <svg viewBox="0 0 320 100" role="img" aria-label={"Price history, low " + money(low) + ", high " + money(high)}>
      <path d={"M8 " + y(budget) + " h304"} stroke="#ab6617" strokeDasharray="5 4" strokeWidth="1.5"/>
      <polyline points={prices.map((p,i) => x(i)+","+y(p)).join(" ")} fill="none" stroke="#087564" strokeWidth="2.5"/>
      {prices.map((p,i) => <circle key={points[i].at} cx={x(i)} cy={y(p)} r={i===index ? 5 : 2.5}
        stroke="white" fill="#087564" onClick={() => select(i)}><title>{money(p)} · {new Date(dates[i]).toLocaleString()}</title></circle>)}
    </svg>
    <div className="chart-range"><span>Low {money(low)}</span><span>High {money(high)}</span></div>
    <small>Dashed line · Target {money(budget)}</small>
    {points.length > 1 ? <input type="range" min="0" max={points.length-1} value={index}
      aria-label="Explore price readings" aria-valuetext={label} onChange={e => select(Number(e.target.value))}/>
      : <small>One reading so far. A trend needs another price check.</small>}
  </figure>
}
