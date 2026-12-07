export type Security = { symbol: string; name: string; reference_price_paise: number; price_band_bps: number; tick_size_paise: number; lot_size: number }
export type FeedTrade = { source: string; external_trade_ref: string; trade: { label: string; buyer: string; seller: string; symbol: string; quantity: number; price_paise: number; deadline: string } }
export type IntakeReport = { rolled_back: boolean; counts: {accepted: number; duplicate: number; rejected: number}; results: {row: number; status: string; field?: string; error?: string; trade_id?: string; external_trade_ref?: string}[] }

export function priceError(security: Security | undefined, quantity: number, paise: number): string | null {
  if (!security) return 'Choose a security from the reference catalogue.'
  if (!Number.isSafeInteger(quantity) || quantity <= 0 || quantity > 100000000 || quantity % security.lot_size) return 'Enter positive whole shares matching the lot size.'
  if (!Number.isSafeInteger(paise) || paise <= 0 || paise > 100000000 || paise % security.tick_size_paise) return 'Price must be positive and match the security tick size.'
  if (Math.abs(paise-security.reference_price_paise)*10000 > security.reference_price_paise*security.price_band_bps) return 'Price is outside the illustrative reference band.'
  return null
}

export function simulatedFeed(pair: {buyer: string; seller: string}, securities: Security[], batch: string, deadline: string, random = Math.random): FeedTrade[] {
  const trades = Array.from({length: 3}, (_,i) => {
    const sec = securities[Math.min(securities.length-1, Math.floor(random()*securities.length))]
    if (!sec) throw new Error('No securities available.')
    return {source:'BROKER_SIM', external_trade_ref:batch+'-'+(i+1), trade:{label:'Broker simulation '+(i+1), ...pair,
      symbol:sec.symbol, quantity:(1+Math.floor(random()*10))*sec.lot_size, price_paise:sec.reference_price_paise, deadline}}
  })
  return [...trades, structuredClone(trades[0]), {...structuredClone(trades[1]), external_trade_ref:batch+'-BAD-PRICE', trade:{...trades[1].trade, price_paise:0}},
    {...structuredClone(trades[2]), external_trade_ref:batch+'-BAD-SYMBOL', trade:{...trades[2].trade,symbol:'NIFTY50'}}]
}
