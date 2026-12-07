import { useEffect, useRef, useState } from 'react'
import { BrutalButton } from './BrutalButton'
import { simulatedFeed, type FeedTrade, type IntakeReport, type Security } from '../intake'
import type { CreationPair } from './RegisterTrade'

type Props = {actor: string; pairs: CreationPair[]; securities: Security[]; api: <T>(path:string,body?:object)=>Promise<T>; updated:()=>Promise<void>}
type LogRow = {id:number; source:string; external_trade_ref:string; outcome:string; field:string|null; reason:string|null}

export function FeedPanel({actor,pairs,securities,api,updated}:Props) {
  const [pairIndex,setPairIndex]=useState(0)
  const [pending,setPending]=useState<FeedTrade[]|null>(()=>{try{return JSON.parse(sessionStorage.getItem('tt-feed-'+actor)||'null')}catch{return null}})
  const [lastBatch,setLastBatch]=useState<FeedTrade[]|null>(null)
  const [report,setReport]=useState<IntakeReport|null>(null)
  const [logs,setLogs]=useState<LogRow[]>([])
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const [atomic,setAtomic]=useState(true)
  const [file,setFile]=useState<File|null>(null)
  const dialog=useRef<HTMLDialogElement>(null)
  useEffect(()=>{let active=true;api<LogRow[]>('/ingestion-log?limit=20').then(rows=>{if(active)setLogs(rows)}).catch(()=>{if(active)setError('Intake history could not be loaded.')});return()=>{active=false}},[actor])
  async function run(work:()=>Promise<IntakeReport>) {
    setBusy(true);setError('')
    try { const result=await work();setReport(result);await updated();setLogs(await api<LogRow[]>('/ingestion-log?limit=20')) }
    catch(e){setError(e instanceof Error?e.message:'Intake failed. Retry the same source references.')}
    finally{setBusy(false)}
  }
  async function sendFeed(replay=false) {
    const pair=pairs[pairIndex]
    if(!pair)return
    await run(async()=>{
      const rows=pending || (replay?lastBatch:null) || simulatedFeed({buyer:pair.buyer,seller:pair.seller},securities,crypto.randomUUID(),new Date(Date.now()+24*3600000).toISOString())
      sessionStorage.setItem('tt-feed-'+actor,JSON.stringify(rows));setPending(rows)
      const result=await api<IntakeReport>('/trades/ingest',{trades:rows,atomic:false})
      sessionStorage.removeItem('tt-feed-'+actor);setPending(null);setLastBatch(rows)
      return result
    })
  }
  return <section className="panel brutal-card intake-panel" aria-label="Executed trade feed">
    <h2>Executed trade feed</h2>
    <p>Simulate upstream executions. Each batch contains three illustrative trades, one duplicate and two deliberately invalid rows. Nothing is sent to an exchange.</p>
    <label>Authorized buyer → seller<select disabled={busy || !!pending} value={pairIndex} onChange={e=>setPairIndex(Number(e.target.value))}>{pairs.map((p,i)=><option key={p.buyer+p.seller} value={i}>{p.buyer_name} → {p.seller_name}</option>)}</select></label>
    <div className="create-actions">
      <BrutalButton disabled={busy || !securities.length} onClick={()=>sendFeed()}>{pending?'Retry pending feed':'Simulate incoming feed'}</BrutalButton>
      {lastBatch && !pending && <BrutalButton variant="secondary" disabled={busy} onClick={()=>sendFeed(true)}>Replay last feed</BrutalButton>}
      <BrutalButton variant="secondary" disabled={busy} onClick={()=>dialog.current?.showModal()}>Import CSV</BrutalButton>
    </div>
    {error && <p role="alert" className="message error">{error}</p>}
    <dialog ref={dialog} aria-labelledby="csv-title" className="csv-dialog">
      <h2 id="csv-title">Import executed trades</h2>
      <p>UTF-8 CSV, at most 128 KiB and 200 rows. Use integer paise and a timezone in the deadline.</p>
      <p><code>source,external_trade_ref,label,buyer,seller,symbol,quantity,price_paise,deadline</code></p>
      <label>CSV file<input type="file" accept=".csv,text/csv" disabled={busy} onChange={e=>setFile(e.target.files?.[0] || null)} /></label>
      <label><input type="checkbox" checked={atomic} disabled={busy} onChange={e=>setAtomic(e.target.checked)} /> All-or-nothing (uncheck to accept valid rows)</label>
      <div className="create-actions"><BrutalButton disabled={busy || !file} onClick={()=>run(async()=>{
        if(!file || file.size>128*1024)throw new Error('Choose a CSV file of at most 128 KiB.')
        const csv=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())
        const result=await api<IntakeReport>('/trades/import',{csv,atomic});dialog.current?.close();return result
      })}>Validate and import</BrutalButton><BrutalButton variant="secondary" onClick={()=>dialog.current?.close()}>Close</BrutalButton></div>
      {error && <p role="alert">{error}</p>}
    </dialog>
    {report && <div role="status"><h3>Last intake report</h3><p>{report.counts.accepted} accepted · {report.counts.duplicate} duplicates · {report.counts.rejected} rejected{report.rolled_back?' — atomic batch rolled back':''}</p>
      <div className="table-scroll"><table><thead><tr><th>Row</th><th>Reference</th><th>Result</th><th>Field / reason</th></tr></thead><tbody>{report.results.map(r=><tr key={r.row}><td>{r.row}</td><td>{r.external_trade_ref || '—'}</td><td>{r.status}</td><td>{r.field ? r.field+': ' : ''}{r.error || r.trade_id || '—'}</td></tr>)}</tbody></table></div></div>}
    <details><summary>Recent ingestion history</summary><div className="table-scroll"><table><thead><tr><th>Source</th><th>Reference</th><th>Outcome</th><th>Reason</th></tr></thead><tbody>{logs.map(r=><tr key={r.id}><td>{r.source}</td><td>{r.external_trade_ref}</td><td>{r.outcome}</td><td>{r.reason || '—'}</td></tr>)}</tbody></table></div></details>
  </section>
}
