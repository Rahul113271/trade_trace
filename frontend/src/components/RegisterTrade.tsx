import { useState } from 'react'
import { BrutalButton } from './BrutalButton'
import { priceError, type Security } from '../intake'

export type CreationPair = { buyer: string; buyer_name: string; seller: string; seller_name: string; symbols: string[] }
type Props = { pairs: CreationPair[]; securities: Security[]; actor: string; submit: (body: object) => Promise<void>; cancel: () => void }

export function RegisterTrade({ pairs, securities, actor, submit, cancel }: Props) {
  const [draft] = useState(() => {
    try { return JSON.parse(JSON.parse(sessionStorage.getItem('tt-create-'+actor) || 'null')?.fingerprint || 'null') }
    catch { return null }
  })
  const [pairIndex, setPairIndex] = useState(() => Math.max(0,pairs.findIndex(p=>p.buyer===draft?.buyer && p.seller===draft?.seller)))
  const [symbol, setSymbol] = useState(draft?.symbol || pairs[0]?.symbols[0] || '')
  const [externalRef, setExternalRef] = useState(draft?.external_trade_ref || '')
  const [label, setLabel] = useState(draft?.label || '')
  const [quantity, setQuantity] = useState(String(draft?.quantity || 10))
  const [price, setPrice] = useState(draft ? (draft.price_paise/100).toFixed(2) : ((securities.find(s=>s.symbol===pairs[0]?.symbols[0])?.reference_price_paise || 100000)/100).toFixed(2))
  const [deadline, setDeadline] = useState(() => {
    const d = new Date(draft?.deadline || Date.now() + 24 * 3600000)
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0,16)
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pair = pairs[pairIndex]
  const paise = Math.round(Number(price) * 100)
  const valid = /^[1-9]\d*$/.test(quantity) && Number(quantity) <= 100000000 && /^\d+(\.\d{1,2})?$/.test(price) && paise > 0 && paise <= 100000000
  return <form className="panel brutal-card create-trade" aria-label="Register executed trade" onSubmit={async e => {
    e.preventDefault()
    if (!pair || !valid || !label.trim()) return setError('Enter a name, whole shares and a positive price with at most two decimal places.')
    const validation = priceError(securities.find(s=>s.symbol===symbol),Number(quantity),paise)
    if (validation) return setError(validation)
    const end = new Date(deadline)
    if (!Number.isFinite(end.getTime())) return setError('Choose a valid deadline.')
    setBusy(true); setError('')
    try {
      const payload = {label:label.trim(),buyer:pair.buyer,seller:pair.seller,symbol,quantity:Number(quantity),price_paise:paise,deadline:end.toISOString(),...(externalRef.trim() ? {external_trade_ref:externalRef.trim()} : {})}
      const storageKey = 'tt-create-'+actor
      const fingerprint = JSON.stringify(payload)
      const previous = JSON.parse(sessionStorage.getItem(storageKey) || 'null')
      const replay = previous?.fingerprint === fingerprint
      if (!replay && (end.getTime() <= Date.now() || end.getTime() > Date.now()+48*3600000)) throw new Error('Choose a future deadline within 48 hours.')
      const request_id = replay ? previous.request_id : crypto.randomUUID()
      sessionStorage.setItem(storageKey,JSON.stringify({fingerprint,request_id}))
      await submit({...payload,request_id})
      sessionStorage.removeItem(storageKey)
    } catch (e) { setError(e instanceof Error ? e.message : 'Registration failed. Retry with the same values.') }
    finally { setBusy(false) }
  }}>
    <h2>Register executed trade</h2><p>Record an already-agreed trade for settlement. This does not place a market order.</p>
    {error && <div role="alert" className="message error">{error}</div>}
    <fieldset disabled={busy}>
      <label>Trade name<input required maxLength={80} value={label} onChange={e=>setLabel(e.target.value)} placeholder="Trade E" /></label>
      <label>Buyer → Seller<select value={pairIndex} onChange={e=>{const i=Number(e.target.value);setPairIndex(i);setSymbol(pairs[i].symbols[0] || '');setPrice(((securities.find(s=>s.symbol===pairs[i].symbols[0])?.reference_price_paise || 100000)/100).toFixed(2))}}>{pairs.map((p,i)=><option key={p.buyer+p.seller} value={i}>{p.buyer_name} → {p.seller_name}</option>)}</select></label>
      <label>Security<select required value={symbol} onChange={e=>{setSymbol(e.target.value);setPrice(((securities.find(s=>s.symbol===e.target.value)?.reference_price_paise || 100000)/100).toFixed(2))}}>{pair?.symbols.map(s=><option key={s} value={s}>{s} — {securities.find(sec=>sec.symbol===s)?.name}</option>)}</select></label>
      <label>External reference (optional)<input maxLength={80} pattern="[A-Za-z0-9][A-Za-z0-9._:-]{0,79}" value={externalRef} onChange={e=>setExternalRef(e.target.value)} /></label>
      <label>Whole shares<input required inputMode="numeric" value={quantity} onChange={e=>setQuantity(e.target.value)} /></label>
      <label>Price per share (INR)<input required inputMode="decimal" value={price} onChange={e=>setPrice(e.target.value)} /></label>
      <label>Settlement deadline (your local time)<input required type="datetime-local" value={deadline} onChange={e=>setDeadline(e.target.value)} /></label>
    </fieldset>
    <p><strong>Total: {valid ? new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(Number(quantity)*paise/100) : '—'}</strong></p>
    <p className="muted">Illustrative reference: INR {((securities.find(s=>s.symbol===symbol)?.reference_price_paise || 0)/100).toFixed(2)}; band ±{(securities.find(s=>s.symbol===symbol)?.price_band_bps || 0)/100}%. Securities names are real for realism; prices and positions are simulated. No real money, no live market data.</p>
    <p className="muted">Advisory scoring is queued after registration. Validate the captured trade before settlement. It never authorizes or blocks settlement.</p>
    <div className="create-actions"><BrutalButton disabled={busy}>{busy ? 'Registering…' : 'Register executed trade'}</BrutalButton><BrutalButton type="button" variant="secondary" disabled={busy} onClick={cancel}>Cancel</BrutalButton></div>
  </form>
}
