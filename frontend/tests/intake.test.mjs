import test from 'node:test'
import assert from 'node:assert/strict'
import { priceError, simulatedFeed } from '../src/intake.ts'

const sec={symbol:'INFY',name:'Infosys',reference_price_paise:100000,price_band_bps:2000,tick_size_paise:5,lot_size:1}
test('illustrative band includes exact boundaries and rejects tick/quantity errors',()=>{
  assert.equal(priceError(sec,10,80000),null)
  assert.equal(priceError(sec,10,120000),null)
  assert.match(priceError(sec,10,120005),/band/)
  assert.match(priceError(sec,10,100001),/tick/)
  assert.match(priceError(sec,1.5,100000),/whole/)
  assert.match(priceError(undefined,1,100000),/catalogue/)
})
test('simulated batch contains replayable duplicate and deliberate rejections',()=>{
  const rows=simulatedFeed({buyer:'buyer',seller:'seller'},[sec],'batch','2027-01-01T00:00:00Z',()=>0.5)
  assert.equal(rows.length,6)
  assert.deepEqual(rows[0],rows[3])
  assert.equal(rows[4].trade.price_paise,0)
  assert.equal(rows[5].trade.symbol,'NIFTY50')
  assert.equal(new Set(rows.map(r=>r.external_trade_ref)).size,5)
  assert.deepEqual(JSON.parse(JSON.stringify(rows)),rows)
})
