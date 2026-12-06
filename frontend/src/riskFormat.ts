export function referenceLabel(feature: string, value = 0) {
  if (feature === 'hours_remaining') return `${value} hours`
  if (feature === 'snapshot_hour_utc') return `${value}:00 UTC`
  if (feature === 'counterparty_late_rate') return `${(value * 100).toFixed(0)}% historical late rate`
  if (feature === 'log_trade_value') return `INR ${Math.round(Math.expm1(value)).toLocaleString('en-IN')} trade value`
  return `${value * 100}% coverage`
}
