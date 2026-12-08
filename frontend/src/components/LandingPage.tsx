import { ArrowDownUp, ArrowRight, Check, ShieldCheck, ClipboardList, Landmark } from 'lucide-react'
import './landing.css'

export function LandingPage() {
  return (
    <div className="landing">
      <a className="landing-skip" href="#workflow">Skip to workflow</a>
      <header className="landing-nav">
        <a className="brand" href="#home" aria-label="TradeTrace home"><span className="brand-icon"><ArrowDownUp size={20} /></span>TradeTrace<span className="brand-dot">.</span></a>
        <nav aria-label="Public navigation"><a href="#workflow">How it works</a><a href="#roles">The workspace</a><a className="landing-button" href="#login">Sign in <ArrowRight size={16} /></a></nav>
      </header>
      <main className="landing-main">
        <section className="landing-hero" aria-labelledby="landing-title">
          <div>
            <span className="landing-tag">SECURITIES SETTLEMENT SIMULATOR</span>
            <h1 id="landing-title">Every trade.<br />Every movement.<br /><span>Accounted for.</span></h1>
            <p className="landing-lead">Follow a trade from the first shortfall to final settlement. Move simulated cash and shares, then see exactly how the books balance.</p>
            <div className="landing-actions"><a className="landing-button landing-button-primary" href="#login">Enter the workspace <ArrowRight size={20} /></a><a className="landing-text-link" href="#workflow">Explore the workflow ↓</a></div>
            <p className="landing-note">Assigned accounts only. Simulated assets. No real money.</p>
          </div>
          <div className="landing-demo" aria-label="Illustrative settlement example, not live account data">
            <div className="landing-demo-top"><span>THE SETTLEMENT TRAIL</span><span>ILLUSTRATION / 01</span></div>
            <div className="landing-ticket"><span>INFY · 10 SHARES</span><strong>₹10,000<span>.00</span></strong><div><span>Buyer → Seller</span><span className="landing-stamp">SETTLED <Check size={16} /></span></div></div>
            <ol className="landing-trail"><li><span>01</span><div><strong>Spot the shortfall</strong><p>₹8,000 available. ₹2,000 still needed.</p></div></li><li><span>02</span><div><strong>Resolve the funding</strong><p>An authorized funding operator adds ₹2,000.</p></div></li><li><span>03</span><div><strong>Settle. Then verify.</strong><p>Cash and shares move in one balanced batch.</p></div></li></ol>
            <div className="landing-demo-bottom"><ShieldCheck size={18} /> TWO CASH ENTRIES. TWO SHARE ENTRIES.</div>
          </div>
        </section>
        <div className="landing-strip"><span>SCOPED ACCESS</span><span aria-hidden="true">✳</span><span>BALANCED ENTRIES</span><span aria-hidden="true">✳</span><span>TRACEABLE OUTCOMES</span></div>
        <section id="workflow" className="landing-section" aria-labelledby="workflow-title">
          <span className="eyebrow">01 / FOLLOW THE MOVEMENT</span><h2 id="workflow-title">A clear path to a balanced ledger.</h2>
          <div className="landing-grid">
            <article><span className="landing-number">01 — REVIEW</span><h3>Know what’s ready.</h3><p>Inspect assigned trades, deadlines and available resources. Advisory scores add context when a prediction is available.</p></article>
            <article><span className="landing-number">02 — RESOLVE</span><h3>Make the next move.</h3><p>Record a shortfall, apply authorized simulated funding and retry settlement. Every attempt leaves a trail.</p></article>
            <article><span className="landing-number">03 — RECONCILE</span><h3>Check both sides.</h3><p>Compare cash balances and share positions with the journal. Inspect the entries behind each posting batch.</p></article>
          </div>
        </section>
        <section id="roles" className="landing-section landing-roles" aria-labelledby="roles-title">
          <div><span className="eyebrow">02 / A WORKSPACE WITH BOUNDARIES</span><h2 id="roles-title">Three roles.<br />Clear responsibilities.</h2><p>Each account sees the trades and actions within its assigned scope.</p></div>
          <div className="landing-role-list"><article><ArrowDownUp /><div><h3>Operator</h3><p>Review assigned trades and attempt or retry settlement.</p></div></article><article><Landmark /><div><h3>Funding operator</h3><p>Add simulated funds to authorized accounts.</p></div></article><article><ClipboardList /><div><h3>Auditor</h3><p>Read trade history and reconciliation, without posting transfers.</p></div></article></div>
        </section>
        <section className="landing-end"><div><span className="eyebrow">FOLLOW THE TRADE. VERIFY THE MOVEMENT.</span><h2>Your settlement desk is ready.</h2><p>Sign in with your assigned workspace account.</p></div><a className="landing-button landing-button-primary" href="#login">Sign in to TradeTrace <ArrowRight size={20} /></a></section>
      </main>
      <footer className="landing-footer"><strong>TradeTrace.</strong><p>A learning environment for securities settlement. AI scores use synthetic data and are advisory only.</p><span>SIMULATION, NOT A BROKERAGE.</span></footer>
    </div>
  )
}
