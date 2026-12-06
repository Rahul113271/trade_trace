import { useEffect, useState } from 'react'
import { useReducedMotion } from '../hooks/useMotionPreferences'
import { Tilt3D } from './Tilt3D'

type StatTileProps = {
  label: string
  value: string
  numericValue?: number
  detail: string
  accent?: 'green' | 'yellow' | 'red' | 'blue'
}

export function StatTile({ label, value, numericValue, detail, accent = 'yellow' }: StatTileProps) {
  const reducedMotion = useReducedMotion()
  const [displayNum, setDisplayNum] = useState<number>(numericValue ?? 0)

  useEffect(() => {
    if (numericValue === undefined || reducedMotion) {
      if (numericValue !== undefined) setDisplayNum(numericValue)
      return
    }
    const start = 0
    const end = numericValue
    if (start === end) {
      setDisplayNum(end)
      return
    }
    const duration = 420
    const startTime = performance.now()
    let rafId = 0

    const tick = (now: number) => {
      const progress = Math.min(1, (now - startTime) / duration)
      const eased = 1 - Math.pow(1 - progress, 3)
      setDisplayNum(Math.round(start + (end - start) * eased))
      if (progress < 1) {
        rafId = requestAnimationFrame(tick)
      }
    }
    rafId = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(rafId)
  }, [numericValue, reducedMotion])

  return (
    <Tilt3D className={`metric metric--${accent}`}>
      <span>{label}</span>
      <strong className="mono">{numericValue !== undefined ? displayNum : value}</strong>
      <small>{detail}</small>
    </Tilt3D>
  )
}
