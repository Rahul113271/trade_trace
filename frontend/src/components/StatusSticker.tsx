import { AlertTriangle, CheckCircle2, Clock, Info } from 'lucide-react'

type StatusVariant = 'settled' | 'open' | 'matched' | 'balanced' | 'mismatch' | 'shortfall' | 'failed' | 'info'

const VARIANT_MAP: Record<StatusVariant, { cls: string; Icon: typeof CheckCircle2; defaultLabel: string }> = {
  settled: { cls: 'status-sticker--settled', Icon: CheckCircle2, defaultLabel: 'Settled' },
  matched: { cls: 'status-sticker--matched', Icon: CheckCircle2, defaultLabel: 'Matched' },
  balanced: { cls: 'status-sticker--balanced', Icon: CheckCircle2, defaultLabel: 'Balanced' },
  open: { cls: '', Icon: Clock, defaultLabel: 'Open' },
  mismatch: { cls: 'status-sticker--mismatch', Icon: AlertTriangle, defaultLabel: 'Mismatch' },
  shortfall: { cls: 'status-sticker--shortfall', Icon: AlertTriangle, defaultLabel: 'Shortfall' },
  failed: { cls: 'status-sticker--failed', Icon: AlertTriangle, defaultLabel: 'Failed' },
  info: { cls: 'status-sticker--info', Icon: Info, defaultLabel: 'Info' },
}

export function StatusSticker({ status, label }: { status: string; label?: string }) {
  const key = status.toLowerCase() as StatusVariant
  const config = VARIANT_MAP[key] || VARIANT_MAP.open
  const { Icon } = config
  return (
    <span className={`status-sticker ${config.cls}`.trim()}>
      <Icon size={13} aria-hidden="true" />
      <span>{label || status}</span>
    </span>
  )
}
