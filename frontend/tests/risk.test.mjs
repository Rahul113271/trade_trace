import test from 'node:test'
import assert from 'node:assert/strict'
import { referenceLabel } from '../src/riskFormat.ts'
test('model references use the feature units', () => {
  assert.equal(referenceLabel('log_trade_value',Math.log1p(10000)),'INR 10,000 trade value')
  assert.equal(referenceLabel('snapshot_hour_utc',12),'12:00 UTC')
  assert.equal(referenceLabel('counterparty_late_rate',.1),'10% historical late rate')
  assert.equal(referenceLabel('cash_coverage',1),'100% coverage')
})
