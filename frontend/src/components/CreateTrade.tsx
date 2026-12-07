import { useState } from 'react'
import { BrutalButton } from './BrutalButton'

export type CreationPair = { buyer: string; buyer_name: string; seller: string; seller_name: string; symbols: string[] }
type Props = { pairs: CreationPair[]; actor: string; submit: (body: object) => Promise<void>; cancel: () => void }

export function CreateTrade({ pairs, actor, submit, cancel }: Props) {
  const [draft] = useState(() => {
    try { return JSON.parse(JSON.parse(sessionStorage.getItem('tt-create-'+actor) || 'null')?.fingerprint || 'null') }
    catch { return null }
  })
  const [pairIndex, setPairIndex] = useState(() => Math.max(0,pairs.findIndex(p=>p.buyer===draft?.buyer && p.seller===draft?.seller)))
  const [symbol, setSymbol] = useState(draft?.symbol || pairs[0]?.symbols[0] || '')
  const [label, setLabel] = useState(draft?.label || '')
  const [quantity, setQuantity] = useState(String(draft?.quantity || 10))
  const [price, setPrice] = useState(draft ? (draft.price_paise/100).toFixed(2) : '1000.00')
  const [deadline, setDeadline] = useState(() => {
    const d = new Date(draft?.deadline || Date.now() + 24 * 3600000)
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0,16)
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pair = pairs[pairIndex]
  const paise = Math.round(Number(price) * 100)
  const valid = /^[1-9]\d*$/.test(quantity) && Number(quantity) <= 100000000 && /^\d+(\.\d{1,2})?$/.test(price) && paise > 0 && paise <= 100000000
  return <form className="panel brutal-card create-trade" aria-label="Create trade" onSubmit={async e => {
    e.preventDefault()
    if (!pair || !valid || !label.trim()) return setError('Enter a name, whole shares and a positive price with at most two decimal places.')
    const end = new Date(deadline)
    if (!Number.isFinite(end.getTime())) return setError('Choose a valid deadline.')
    setBusy(true); setError('')
    try {
      const payload = {label:label.trim(),buyer:pair.buyer,seller:pair.seller,symbol,quantity:Number(quantity),price_paise:paise,deadline:end.toISOString()}
      const storageKey = 'tt-create-'+actor
      const fingerprint = JSON.stringify(payload)
      const previous = JSON.parse(sessionStorage.getItem(storageKey) || 'null')
      const replay = previous?.fingerprint === fingerprint
      if (!replay && (end.getTime() <= Date.now() || end.getTime() > Date.now()+48*3600000)) throw new Error('Choose a future deadline within 48 hours.')
      const request_id = replay ? previous.request_id : crypto.randomUUID()
      sessionStorage.setItem(storageKey,JSON.stringify({fingerprint,request_id}))
      await submit({...payload,request_id})
      sessionStorage.removeItem(storageKey)
    } catch (e) { setError(e instanceof Error ? e.message : 'Creation failed. Retry with the same values.') }
    finally { setBusy(false) }
  }}>
    <h2>Create a trade</h2><p>Use an authorized account pair. Creation moves no cash or shares.</p>
    {error && <div role="alert" className="message error">{error}</div>}
    <fieldset disabled={busy}>
      <label>Trade name<input required maxLength={80} value={label} onChange={e=>setLabel(e.target.value)} placeholder="Trade E" /></label>
      <label>Buyer → Seller<select value={pairIndex} onChange={e=>{const i=Number(e.target.value);setPairIndex(i);setSymbol(pairs[i].symbols[0] || '')}}>{pairs.map((p,i)=><option key={p.buyer+p.seller} value={i}>{p.buyer_name} → {p.seller_name}</option>)}</select></label>
      <label>Security<select required value={symbol} onChange={e=>setSymbol(e.target.value)}>{pair?.symbols.map(s=><option key={s}>{s}</option>)}</select></label>
      <label>Whole shares<input required inputMode="numeric" value={quantity} onChange={e=>setQuantity(e.target.value)} /></label>
      <label>Price per share (INR)<input required inputMode="decimal" value={price} onChange={e=>setPrice(e.target.value)} /></label>
      <label>Settlement deadline (your local time)<input required type="datetime-local" value={deadline} onChange={e=>setDeadline(e.target.value)} /></label>
    </fieldset>
    <p><strong>Total: {valid ? new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(Number(quantity)*paise/100) : '—'}</strong></p>
    <p className="muted">Advisory scoring is queued after creation. It never authorizes or blocks settlement.</p>
    <div className="create-actions"><BrutalButton disabled={busy}>{busy ? 'Creating…' : 'Create trade'}</BrutalButton><BrutalButton type="button" variant="secondary" disabled={busy} onClick={cancel}>Cancel</BrutalButton></div>
  </form>
}
