import { lazy, StrictMode, Suspense, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { createClient, type Session } from '@supabase/supabase-js'
import { AnimatePresence, motion } from 'framer-motion'
import { Activity, ArrowDownUp, CheckCircle2, ClipboardList, Landmark, LogOut, RefreshCw, ShieldCheck } from 'lucide-react'
import './style.css'
import { authOptions } from './authStorage'
import { referenceLabel } from './riskFormat'
import { useIsMobile, useReducedMotion } from './hooks/useMotionPreferences'
import { BrutalButton } from './components/BrutalButton'
import { BrutalCard } from './components/BrutalCard'
import { BrutalTable } from './components/BrutalTable'
import { SettlementAnimation, type SettlementAnimState } from './components/SettlementAnimation'
import { StatTile } from './components/StatTile'
import { StatusSticker } from './components/StatusSticker'
import { Tilt3D } from './components/Tilt3D'
import { RegisterTrade, type CreationPair } from './components/RegisterTrade'
import { FeedPanel } from './components/FeedPanel'
import type { Security } from './intake'
import { LandingPage } from './components/LandingPage'
import { HeroStaticFallback } from './components/3d/HeroStaticFallback'

const HeroLedgerScene = lazy(() => import('./components/3d/HeroLedgerScene'))

const url = import.meta.env.VITE_SUPABASE_URL
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY
const configured = Boolean(url && key && !url.includes('YOUR-PROJECT'))
const supabase = configured ? createClient(url, key, { auth: authOptions(sessionStorage) }) : null
const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000'
type Trade = { id: string; label: string; buyer: string; seller: string; symbol: string; quantity: number; price_paise: number; deadline: string; status: string; can_settle: boolean; intake_state?: string; created_by?: string; checker_required?: boolean; settled_by?: string }
type Account = { id: string; name: string; cash_paise: number; can_fund: boolean }
type Attempt = { id: number; outcome: string; created_at: string; cash_shortfall_paise: number; shares_shortfall: number; request_id: string; batch_id: string | null }
type Score = { id: number; probability: number; model_version: string; snapshot_at: string; scored_at: string; features?: { cash_coverage: number; share_coverage: number; hours_remaining: number; resources_sufficient_at_snapshot?: boolean; explanation_method?: string; outside_training_range?: string[]; factors?: { feature: string; direction: string; reference_value?: number; risk_difference_percentage_points?: number }[]; evaluation?: { roc_auc: number; brier_score: number } } }
type Timeline = { events?: {id:number; state:string; actor:string; created_at:string}[]; attempts: Attempt[]; scores: Score[]; scoring?: { status: string; reason?: string } }
type Batch = { id: string; kind: string; balanced: boolean; cash_entries: number; securities_entries: number }
type Report = { balances: { account_id: string; asset: string; balance: number; journal_balance: number; matches: boolean }[]; batches: Batch[] }
type Capabilities = { can_settle: boolean; can_fund: boolean; can_read: boolean }
type Dashboard = { actor_id: string; capabilities: Capabilities; trades: Trade[]; accounts: Account[]; report: Report }
const money = (paise: number) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' }).format(paise / 100)
const date = (value: string) => new Date(value).toLocaleString()
let refreshing: Promise<Session | null> | null = null
function renewSession() {
  if (!refreshing) refreshing = (async () => {
    const result = await supabase!.auth.refreshSession()
    return result.error ? null : result.data.session
  })().finally(() => { refreshing = null })
  return refreshing
}

function App() {
  const [publicPage, setPublicPage] = useState(() => window.location.hash === '#login' ? 'login' : 'home')
  useEffect(() => {
    const syncPage = () => setPublicPage(window.location.hash === '#login' ? 'login' : 'home')
    window.addEventListener('hashchange', syncPage)
    return () => window.removeEventListener('hashchange', syncPage)
  }, [])
  const [session, setSession] = useState<Session | null>(null)
  const [creationPairs, setCreationPairs] = useState<CreationPair[]>([])
  const [securities, setSecurities] = useState<Security[]>([])
  const [creating, setCreating] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [trades, setTrades] = useState<Trade[]>([])
  const [accounts, setAccounts] = useState<Account[]>([])
  const [selected, setSelected] = useState('')
  const [timeline, setTimeline] = useState<Timeline>({ attempts: [], scores: [] })
  const [report, setReport] = useState<Report>({ balances: [], batches: [] })
  const [tab, setTab] = useState('desk')
  const [amount, setAmount] = useState('2000.00')
  const [accountId, setAccountId] = useState('')
  const [page, setPage] = useState(0)
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null)
  const [loading, setLoading] = useState(false)
  const [settlementAnim, setSettlementAnim] = useState<SettlementAnimState>(null)
  const activeUser = useRef<string | null>(null)
  const loadVersion = useRef(0)
  const selectedRef = useRef(selected)
  selectedRef.current = selected
  const reducedMotion = useReducedMotion()
  const isMobile = useIsMobile()
  const role = capabilities?.can_settle ? (capabilities.can_fund ? 'Operator + funding' : 'Operator') : capabilities?.can_fund ? 'Funding operator' : capabilities?.can_read ? 'Auditor · read-only' : 'No assigned access'
  const deskTitle = !capabilities ? 'Workspace' : capabilities.can_settle ? 'Settlement desk' : capabilities.can_fund ? 'Funding desk' : 'Trade history'
  // Uncertain mutations retain their IDs until a definitive response.
  const [pending, setPending] = useState<Record<string, string>>({})
  const trade = trades.find(t => t.id === selected)

  useEffect(() => {
    const listener = supabase?.auth.onAuthStateChange((event, next) => {
      if (activeUser.current !== (next?.user.id || null)) {
        activeUser.current = next?.user.id || null
        loadVersion.current += 1
        setCreationPairs([]); setSecurities([]); setCreating(false); setCapabilities(null); setTrades([]); setAccounts([]); setTimeline({ attempts: [], scores: [] })
        setReport({ balances: [], batches: [] }); setSelected(''); setAccountId(''); setPage(0); setTab('desk'); setNotice(''); setError(''); setSettlementAnim(null)
      }
      setSession(next)
      if (event === 'SIGNED_IN') setError('')
      if (next) {
        try { setPending(JSON.parse(sessionStorage.getItem('tt-pending-' + next.user.id) || '{}')) }
        catch { setPending({}) }
      }
      if (!next) { setTrades([]); setAccounts([]); setTimeline({ attempts: [], scores: [] }); setReport({ balances: [], batches: [] }); setPending({}); setSelected(''); setPage(0); setSettlementAnim(null) }
    })
    return () => listener?.data.subscription.unsubscribe()
  }, [])

  async function api<T>(path: string, body?: object): Promise<T> {
    const current = await supabase?.auth.getSession()
    const token = current?.data.session?.access_token
    if (!token) throw new Error('Please sign in again.')
    const send = (accessToken: string) => fetch(apiUrl + path, {
      method: body ? 'POST' : 'GET',
      headers: { Authorization: 'Bearer ' + accessToken, ...(body ? { 'Content-Type': 'application/json' } : {}) },
      ...(body ? { body: JSON.stringify(body) } : {}),
      signal: AbortSignal.timeout(30000)
    })
    let res = await send(token)
    if (res.status === 401) {
      const latest = (await supabase!.auth.getSession()).data.session
      if (!latest || latest.user.id !== current?.data.session?.user.id) throw new Error('Session changed. Please reload.')
      const renewed = latest.access_token !== token ? latest : await renewSession()
      if (!renewed || renewed.user.id !== current?.data.session?.user.id) throw new Error('Session expired. Sign out and sign in again.')
      // Retry at most once, preserving the original mutation body and request ID.
      res = await send(renewed.access_token)
      if (res.status === 401) throw new Error('Session could not be verified. Sign out and sign in again.')
    }
    if ((await supabase!.auth.getSession()).data.session?.user.id !== current?.data.session?.user.id) throw new Error('Session changed. Please reload.')
    const data = await res.json()
    if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'The request was rejected. Check the input.')
    return data as T
  }

  async function refresh() {
    const user = activeUser.current
    if (!user) return
    const version = ++loadVersion.current
    setLoading(true); setError('')
    try {
      const suffix = '?limit=50&offset=' + page * 50
      const data = await api<Dashboard>('/dashboard' + suffix)
      if (version !== loadVersion.current || user !== activeUser.current || data.actor_id !== user) return
      const { trades: ts, accounts: ac, report: rep } = data
      if (!capabilities) setTab(data.capabilities.can_settle || data.capabilities.can_fund ? 'desk' : 'reconciliation')
      setCapabilities(data.capabilities); setTrades(ts); setAccounts(ac); setReport(rep)
      setSelected(previous => ts.some(t => t.id === previous) ? previous : ts[0]?.id || '')
      setAccountId(previous => ac.some(a => a.id === previous && a.can_fund) ? previous : ac.find(a => a.can_fund)?.id || '')
      // Refresh the current timeline too: the independent worker may have saved a
      // newer score without changing the selected trade or the signed-in user.
      if (selected && ts.some(t => t.id === selected)) {
        const detail = await api<Timeline>('/trades/' + selected + '/timeline')
        if (version === loadVersion.current && user === activeUser.current && selected === selectedRef.current) setTimeline(detail)
      }
    } catch (e) {
      if (version === loadVersion.current && user === activeUser.current) setError(e instanceof Error ? e.message : 'Could not load your workspace. Please refresh.')
    } finally {
      if (version === loadVersion.current) setLoading(false)
    }
  }
  useEffect(() => {
    let active = true
    if (session) api<{pairs: CreationPair[]; securities: Security[]}>('/trade-options').then(r => { if (active) { setCreationPairs(r.pairs); setSecurities(r.securities) } }).catch(() => { if (active) setCreationPairs([]) })
    return () => { active = false }
  }, [session?.user.id])
  useEffect(() => {
    if (!session || !selected || timeline.scoring?.status !== 'pending') return
    let active = true
    const timer = window.setInterval(() => {
      api<Timeline>('/trades/'+selected+'/timeline').then(r=>{if(active) setTimeline(r)}).catch(()=>{})
    },5000)
    return () => { active=false; window.clearInterval(timer) }
  },[session?.user.id,selected,timeline.scoring?.status])
  useEffect(() => { if (session) refresh().catch(e => setError(e.message)) }, [session?.user.id, page])
  useEffect(() => {
    let active = true
    setTimeline({ attempts: [], scores: [] })
    setSettlementAnim(null)
    if (session && selected) api<Timeline>('/trades/' + selected + '/timeline').then(t => { if (active) setTimeline(t) }).catch(e => { if (active) setError(e.message) })
    return () => { active = false }
  }, [selected, session?.user.id])

  async function run(action: () => Promise<void>) {
    setBusy(true); setError(''); setNotice('')
    try { await action() } catch (e) { setError(e instanceof Error ? e.message : 'Request failed') } finally { setBusy(false) }
  }

  async function mutation(path: string, body: object = {}) {
    const identity = path + JSON.stringify(body)
    const requestId = pending[identity] || crypto.randomUUID()
    const nextPending = { ...pending, [identity]: requestId }
    // Persist only request IDs, scoped to the actor, so reloads can safely resume.
    // Refuse the write if storage is unavailable rather than lose an uncertain funding ID.
    sessionStorage.setItem('tt-pending-' + session!.user.id, JSON.stringify(nextPending))
    setPending(nextPending)
    const result = await api<{ status: string; batch_id?: string; cash_shortfall_paise?: number; shares_shortfall?: number }>(path, { ...body, request_id: requestId })
    delete nextPending[identity]
    sessionStorage.setItem('tt-pending-' + session!.user.id, JSON.stringify(nextPending))
    setPending({ ...nextPending })
    if (path.endsWith('/settle')) {
      setSettlementAnim({
        key: Date.now(),
        outcome: result.status === 'insufficient_resources' ? 'shortfall' : 'settled',
        label: trade?.label || 'Trade'
      })
    }
    setNotice(result.status === 'insufficient_resources'
      ? 'Attempt recorded. Cash shortfall: ' + money(result.cash_shortfall_paise || 0) + '; share shortfall: ' + (result.shares_shortfall || 0) + '. No transfer posted.'
      : 'Committed successfully. Reference: ' + result.batch_id)
    await refresh()
    if (selected) setTimeline(await api<Timeline>('/trades/' + selected + '/timeline'))
  }

  const transition = reducedMotion ? { duration: 0 } : { duration: 0.24, ease: 'easeOut' as const }
  const openCount = trades.filter(t => t.status === 'open').length
  const settledCount = trades.filter(t => t.status === 'settled').length
  const balanceStatus = report.balances.length ? (report.balances.every(b => b.matches) ? 'Matched' : 'Review') : 'No data'
  const balanceAccent = report.balances.length ? (report.balances.every(b => b.matches) ? 'green' : 'red') : 'yellow'

  if (!session && publicPage === 'home') return <LandingPage />

  return (
    <div className="app">
      <aside>
        <a className="brand" href="/">
          <span className="brand-icon"><ArrowDownUp size={20} /></span>
          TradeTrace<span className="brand-dot">.</span>
        </a>
        <div className="workspace">
          <span className="avatar">TT</span>
          <div>
            {session ? (capabilities ? role : 'Loading access…') : 'Settlement workspace'}
            <small>{session?.user.email || 'SIMULATED MARKET'}</small>
          </div>
        </div>
        <p className="nav-label">WORKSPACE</p>
        <nav>
          <button className={tab === 'desk' ? 'active' : ''} onClick={() => setTab('desk')}>
            <Activity size={18} /> {deskTitle}
          </button>
          <button className={tab === 'reconciliation' ? 'active' : ''} onClick={() => setTab('reconciliation')}>
            <ClipboardList size={18} /> Reconciliation
          </button>
        </nav>
        <div className="sidebar-bottom">
          <ShieldCheck size={20} />
          <strong>Every movement accounted for</strong>
          <p>Scoped access. Balanced posting. Traceable outcomes.</p>
          <span>TradeTrace / v0.1</span>
        </div>
      </aside>

      <main>
        <header>
          <div>
            <span className="eyebrow">OPERATIONS / {tab === 'desk' ? deskTitle.toUpperCase() : 'RECONCILIATION'}</span>
            <h1>{!session ? 'Sign in' : tab === 'desk' ? deskTitle : 'Reconciliation'}</h1>
          </div>
          <div className="header-actions">
            <span className="environment">Simulation</span>
            {session && (
              <button className="icon-button" aria-label="Sign out" onClick={() => supabase?.auth.signOut()}>
                <LogOut size={18} />
              </button>
            )}
          </div>
        </header>

        <div className="intro">
          <p>{!session ? <a href="#home">← Back to overview</a> : 'Follow the trade. Verify the movement.'}</p>
          {session && (
            <BrutalButton variant="secondary" disabled={busy || loading} onClick={() => run(refresh)}>
              <RefreshCw size={15} /> {loading ? 'Loading…' : 'Refresh'}
            </BrutalButton>
          )}
        </div>

        {session && creationPairs.length > 0 && !creating && <BrutalButton onClick={() => setCreating(true)}>Register executed trade</BrutalButton>}
        {session && creating && <RegisterTrade pairs={creationPairs} securities={securities} actor={session.user.id} cancel={()=>setCreating(false)} submit={async body=>{
          const result = await api<{trade_id:string}>('/trades',body)
          await refresh()
          const created = await api<Trade>('/trades/'+result.trade_id)
          setTrades(previous=>[created,...previous.filter(t=>t.id!==created.id)].slice(0,50))
          setSelected(result.trade_id); setTab('desk'); setCreating(false)
          setNotice('Executed trade registered. Validate it before settlement. Advisory scoring queued. Reference: '+result.trade_id)
        }} />}
        {session && creationPairs.length > 0 && tab === 'desk' && <FeedPanel key={session.user.id} actor={session.user.id} pairs={creationPairs} securities={securities} api={api} updated={refresh} />}
        {error && <div role="alert" className="message error">{error}</div>}
        {notice && <div role="status" className="message success">{notice}</div>}

        <AnimatePresence mode="wait">
          {!session ? (
            <motion.section
              key="login"
              className="login-layout"
              initial={reducedMotion ? false : { opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={reducedMotion ? undefined : { opacity: 0 }}
              transition={transition}
            >
              <div className="login-story">
                <span className="eyebrow">CLEAR FROM START TO SETTLEMENT</span>
                <h2>One trade.<br />A complete trail.</h2>
                <p>Review readiness, resolve shortfalls, and verify every cash and share movement from one workspace.</p>
                <div className="flow">
                  <span>Review</span><i aria-hidden="true" /><span>Settle</span><i aria-hidden="true" /><span>Reconcile</span>
                </div>
                <small>Simulated funding and securities. No real money movements.</small>
                <div className="hero-3d-wrap">
                  {reducedMotion || isMobile ? (
                    <HeroStaticFallback />
                  ) : (
                    <Suspense fallback={<HeroStaticFallback />}>
                      <HeroLedgerScene />
                    </Suspense>
                  )}
                </div>
              </div>

              <Tilt3D>
                <form
                  className="panel brutal-card login"
                  onSubmit={e => {
                    e.preventDefault()
                    run(async () => {
                      if (!supabase) throw new Error('Configure the Supabase connection first.')
                      const { error } = await supabase.auth.signInWithPassword({ email, password })
                      if (error) throw new Error('Sign-in failed. Check your email and password.')
                      setPassword('')
                    })
                  }}
                >
                  <div className="section-icon"><ShieldCheck size={22} /></div>
                  <h2>Welcome to your desk</h2>
                  <p>Sign in with your assigned workspace account.</p>
                  {!configured && <div className="message">Setup required: add the Supabase URL and publishable key to frontend/.env. See the project README.</div>}
                  <label>Email<input type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} /></label>
                  <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} /></label>
                  <BrutalButton variant="primary" disabled={busy || !configured}>{busy ? 'Signing in…' : 'Sign in'}</BrutalButton>
                  <small>Access is limited to your assigned trades and accounts.</small>
                </form>
              </Tilt3D>
            </motion.section>
          ) : !capabilities ? (
            <BrutalCard key="loading">
              <div className="empty" role="status">{loading ? 'Loading your authorized workspace…' : 'Workspace not loaded. Use Refresh to retry.'}</div>
            </BrutalCard>
          ) : (
            <motion.div
              key={tab}
              initial={reducedMotion ? false : { opacity: 0, y: 12, rotateX: 3 }}
              animate={{ opacity: 1, y: 0, rotateX: 0 }}
              exit={reducedMotion ? undefined : { opacity: 0, y: -8 }}
              transition={transition}
              style={{ transformPerspective: 1000 }}
            >
              <div className="metrics">
                <StatTile label="Trades on this page" value={String(trades.length)} numericValue={trades.length} detail="Within your assigned scope" accent="blue" />
                <StatTile label="Awaiting settlement" value={String(openCount)} numericValue={openCount} detail="Open trades on this page" accent="yellow" />
                <StatTile label="Settled" value={String(settledCount)} numericValue={settledCount} detail="Committed to the ledger" accent="green" />
                <StatTile label="Balance checks" value={balanceStatus} detail="Journal vs. current balances" accent={balanceAccent} />
              </div>

              {tab === 'desk' ? (
                <div className="desk-grid">
                  <div style={{ display: 'flex', flexDirection: 'column' }}>
                    <BrutalCard>
                      <div className="panel-title">
                        <h2>Trade queue</h2>
                        <span className="pill">{trades.length} trades</span>
                      </div>
                      <BrutalTable
                        headers={['Trade / security', 'Value', 'Status', '']}
                        isEmpty={!trades.length}
                        empty={<div className="empty">No assigned trades on this page.</div>}
                      >
                        {trades.map(t => (
                          <tr key={t.id} className={selected === t.id ? 'selected' : ''}>
                            <td>
                              <strong>{t.label}</strong>
                              <small>{t.quantity} × {t.symbol}</small>
                            </td>
                            <td className="mono">{money(t.quantity * t.price_paise)}</td>
                            <td><StatusSticker status={t.intake_state || t.status} /></td>
                            <td>
                              <button className="text-button" onClick={() => setSelected(t.id)}>Review</button>
                            </td>
                          </tr>
                        ))}
                      </BrutalTable>
                    </BrutalCard>

                    {capabilities.can_fund && (
                      <BrutalCard className="funding" style={{ order: -1 }}>
                        <div className="panel-title">
                          <h2><Landmark size={18} /> Simulated funding</h2>
                          <span className="pill mono">
                            {accounts.find(a => a.id === accountId) ? money(accounts.find(a => a.id === accountId)!.cash_paise) : 'INR'}
                          </span>
                        </div>
                        {accounts.some(a => a.can_fund) ? (
                          <form
                            onSubmit={e => {
                              e.preventDefault()
                              run(async () => {
                                if (!/^\d{1,8}(\.\d{1,2})?$/.test(amount)) throw new Error('Enter a positive amount with at most two decimal places.')
                                const [whole, fraction = ''] = amount.split('.')
                                const paise = Number(whole) * 100 + Number(fraction.padEnd(2, '0'))
                                await mutation('/accounts/' + accountId + '/top-ups', { amount_paise: paise })
                              })
                            }}
                          >
                            <label>
                              Authorized account
                              <select value={accountId} onChange={e => setAccountId(e.target.value)}>
                                {accounts.filter(a => a.can_fund).map(a => (
                                  <option key={a.id} value={a.id}>{a.name} · {money(a.cash_paise)}</option>
                                ))}
                              </select>
                            </label>
                            <label>
                              Amount (INR)
                              <input inputMode="decimal" value={amount} onChange={e => setAmount(e.target.value)} required />
                            </label>
                            <BrutalButton variant="primary" disabled={busy}>Apply top-up</BrutalButton>
                          </form>
                        ) : (
                          <div className="empty">No fundable accounts on this page.</div>
                        )}
                      </BrutalCard>
                    )}
                  </div>

                  <Tilt3D maxDeg={3}>
                    <BrutalCard className="detail">
                      <div className="panel-title">
                        <h2>{trade?.label || 'Trade detail'}</h2>
                        <Activity size={18} />
                      </div>
                      {trade ? (
                        <>
                          <div className="trade-value">
                            {money(trade.quantity * trade.price_paise)}
                            <span>{trade.quantity} shares · {trade.symbol}</span>
                          </div>
                          <dl>
                            <div><dt>Deadline</dt><dd>{date(trade.deadline)}</dd></div>
                            <div><dt>Status</dt><dd><StatusSticker status={trade.intake_state || trade.status} /></dd></div>
                          </dl>
                          {trade.intake_state && <p className="muted">{trade.checker_required ? 'Four-eyes required: a different operator must settle this trade.' : 'Four-eyes is not required under the policy recorded at capture; the registering operator may settle after validation.'}</p>}
                          {trade.checker_required && trade.created_by===session?.user.id && trade.status!=='settled' && <p role="status">You registered this trade. Ask another authorized operator to settle it.</p>}
                          {trade.can_settle && ['CAPTURED','FAILED'].includes(trade.intake_state || '') && <BrutalButton full disabled={busy} onClick={()=>run(async()=>{
                            await api('/trades/'+trade.id+'/validate',{request_id:crypto.randomUUID()});await refresh();setTimeline(await api<Timeline>('/trades/'+trade.id+'/timeline'));setNotice('Trade validated. Settlement can now check cash and shares.')
                          })}>Validate executed trade</BrutalButton>}
                          <SettlementAnimation state={settlementAnim} />
                          {trade.can_settle && (
                            <BrutalButton
                              variant="primary"
                              full
                              disabled={busy || trade.status === 'settled' || (!!trade.intake_state && trade.intake_state!=='VALIDATED') || (!!trade.checker_required && trade.created_by===session?.user.id)}
                              onClick={() => run(() => mutation('/trades/' + trade.id + '/settle'))}
                            >
                              {busy ? 'Processing…' : trade.status === 'settled' ? 'Settlement committed' : 'Attempt settlement'}
                            </BrutalButton>
                          )}
                          <h3>AI risk assessment</h3>
                          {timeline.scores[0] ? (
                            <RiskAssessment score={timeline.scores[0]} trade={trade} />
                          ) : (
                            <div><p className="muted">Scoring: {timeline.scoring?.status || 'unavailable'}. {timeline.scoring?.reason || 'No score recorded.'} Scoring does not block settlement; validation and resource checks still apply.</p>
                            {trade.can_settle && trade.status === 'open' && timeline.scoring?.status !== 'pending' && <BrutalButton variant="secondary" disabled={busy} onClick={()=>run(async()=>{
                              await api('/trades/'+trade.id+'/score',{request_id:crypto.randomUUID()})
                              setTimeline(await api<Timeline>('/trades/'+trade.id+'/timeline'))
                            })}>Retry scoring</BrutalButton>}</div>
                          )}
                          <h3>Trade lifecycle</h3>
                          {timeline.events?.length ? <ol className="timeline">{timeline.events.map(e=><li key={e.id}><strong>{e.state}</strong><small>{date(e.created_at)}</small><small>Actor: {e.actor}</small></li>)}</ol> : <p className="muted">Legacy record: captured before explicit review was introduced.</p>}
                          <h3>Settlement attempts</h3>
                          {timeline.attempts.length ? (
                            <ol className="timeline">
                              {timeline.attempts.map(a => (
                                <li key={a.id}>
                                  <strong>{a.outcome === 'settled' ? 'Settlement committed' : 'Resources insufficient'}</strong>
                                  <small>{date(a.created_at)}</small>
                                  {a.cash_shortfall_paise > 0 && <p>{money(a.cash_shortfall_paise)} cash shortfall</p>}
                                  {a.shares_shortfall > 0 && <p>{a.shares_shortfall} shares short</p>}
                                  <code>{a.batch_id || a.request_id}</code>
                                </li>
                              ))}
                            </ol>
                          ) : (
                            <p className="muted">No settlement attempts yet.</p>
                          )}
                          <small>Latest 50 attempts and scores.</small>
                        </>
                      ) : (
                        <div className="empty">Select a trade to see its history.</div>
                      )}
                    </BrutalCard>
                  </Tilt3D>
                </div>
              ) : (
                <>
                  <BrutalCard>
                    <div className="panel-title">
                      <h2>Balances against journal</h2>
                      <CheckCircle2 size={19} />
                    </div>
                    <BrutalTable headers={['Account', 'Asset', 'Balance', 'Journal', 'Check']}>
                      {report.balances.map(b => (
                        <tr key={b.account_id + b.asset}>
                          <td>{accounts.find(a => a.id === b.account_id)?.name || b.account_id}</td>
                          <td className="mono">{b.asset}</td>
                          <td className="mono">{b.asset === 'INR' ? money(b.balance) : b.balance}</td>
                          <td className="mono">{b.asset === 'INR' ? money(b.journal_balance) : b.journal_balance}</td>
                          <td>
                            <motion.div
                              style={{ display: 'inline-block' }}
                              initial={reducedMotion ? false : b.matches ? { scale: 0.85, rotateY: -40 } : { x: 0 }}
                              whileInView={
                                reducedMotion
                                  ? undefined
                                  : b.matches
                                    ? { scale: 1, rotateY: 0 }
                                    : { x: [0, -6, 6, -4, 4, 0] }
                              }
                              viewport={{ once: true, amount: 0.6 }}
                              transition={{ duration: 0.4 }}
                            >
                              <StatusSticker status={b.matches ? 'matched' : 'mismatch'} />
                            </motion.div>
                          </td>
                        </tr>
                      ))}
                    </BrutalTable>
                  </BrutalCard>

                  <BrutalCard>
                    <div className="panel-title">
                      <h2>Posting batches</h2>
                    </div>
                    <BrutalTable headers={['Reference', 'Operation', 'Cash entries', 'Securities entries', 'Check']}>
                      {report.batches.map(b => (
                        <tr key={b.id}>
                          <td><code>{b.id}</code></td>
                          <td className="mono">{b.kind}</td>
                          <td className="mono">{b.cash_entries}</td>
                          <td className="mono">{b.securities_entries}</td>
                          <td><StatusSticker status={b.balanced ? 'balanced' : 'mismatch'} /></td>
                        </tr>
                      ))}
                    </BrutalTable>
                  </BrutalCard>
                </>
              )}

              <div className="pagination">
                <BrutalButton variant="secondary" disabled={busy || page === 0} onClick={() => setPage(p => p - 1)}>Previous</BrutalButton>
                <span>Page {page + 1} · up to 50 records per section</span>
                <BrutalButton variant="secondary" disabled={busy || Math.max(trades.length, accounts.length, report.batches.length, report.balances.length) < 50} onClick={() => setPage(p => p + 1)}>Next</BrutalButton>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        <footer>TradeTrace <span>Securities names are real for realism; prices and positions are simulated. No real money, no live market data.</span></footer>
      </main>
    </div>
  )
}

function RiskAssessment({ score, trade }: { score: Score; trade: Trade }) {
  const f = score.features
  const labels: Record<string, string> = { cash_coverage: 'Cash coverage', share_coverage: 'Share coverage', hours_remaining: 'Time remaining', counterparty_late_rate: 'Counterparty history', log_trade_value: 'Trade size', snapshot_hour_utc: 'Snapshot hour' }
  return (
    <div className="score">
      <strong className="mono">{(score.probability * 100).toFixed(1)}% simulated failure risk</strong>
      <p className="muted">Experimental model trained on synthetic outcomes. This is not a verified forecast or permission to settle.</p>
      {f && (
        <>
          <h4>Resources at the scoring snapshot</h4>
          <strong>{f.cash_coverage >= 1 && f.share_coverage >= 1 ? 'Cash and shares were sufficient' : 'Resource shortfall existed'}</strong>
          <small>Cash coverage: {(f.cash_coverage * 100).toFixed(0)}% · Shares: {(f.share_coverage * 100).toFixed(0)}% (capped at 200%)</small>
          {f.cash_coverage < 1 && <small>Cash shortfall: approximately {money(Math.round((1 - f.cash_coverage) * trade.quantity * trade.price_paise))}</small>}
          {f.share_coverage < 1 && <small>Share shortfall: approximately {Math.round((1 - f.share_coverage) * trade.quantity)}</small>}
          <small>{f.hours_remaining.toFixed(1)} hours remained until the deadline.</small>
          <p className="muted">Historical snapshot: funding or settlement since then may have changed these balances. PostgreSQL checks resources again when settling.</p>
          {!!f.outside_training_range?.length && <p role="status">Use caution: {f.outside_training_range.map(name => labels[name] || name).join(', ')} is outside the observed training range.</p>}
          {f.factors && (
            <>
              <h4>What influenced this estimate</h4>
              <ul>
                {f.factors.map(factor => (
                  <li key={factor.feature}>
                    {f.explanation_method === 'one_feature_reference'
                      ? `${labels[factor.feature] || factor.feature}: ${factor.direction} estimated risk by ${Math.abs(factor.risk_difference_percentage_points || 0).toFixed(1)} percentage points compared with ${referenceLabel(factor.feature, factor.reference_value)}, holding other inputs fixed.`
                      : `${labels[factor.feature] || factor.feature} ${factor.direction} risk relative to the training average.`}
                  </li>
                ))}
              </ul>
              <small>Model comparisons, not proof of cause. Individual differences should not be added together.</small>
            </>
          )}
          {f.evaluation && <small>Synthetic test set: ROC AUC {f.evaluation.roc_auc.toFixed(3)} · Brier score {f.evaluation.brier_score.toFixed(3)}. These do not measure real-world accuracy.</small>}
        </>
      )}
      <small>Model: {score.model_version}</small>
      <small>Snapshot: {date(score.snapshot_at)}</small>
      <small>Saved: {date(score.scored_at)}</small>
      {trade.status === 'settled' && <small>Trade settled. This prediction is retained as history.</small>}
    </div>
  )
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
