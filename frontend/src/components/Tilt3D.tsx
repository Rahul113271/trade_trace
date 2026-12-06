import { useRef, useState, type ReactNode } from 'react'
import { useIsMobile, useReducedMotion } from '../hooks/useMotionPreferences'
import { theme } from '../theme'

type Tilt3DProps = {
  children: ReactNode
  className?: string
  maxDeg?: number
}

export function Tilt3D({ children, className = '', maxDeg = theme.motion.maxTiltDeg }: Tilt3DProps) {
  const ref = useRef<HTMLDivElement>(null)
  const reducedMotion = useReducedMotion()
  const isMobile = useIsMobile()
  const [transform, setTransform] = useState('')
  const [shadow, setShadow] = useState('')

  const disabled = reducedMotion || isMobile

  function handleMove(e: React.MouseEvent<HTMLDivElement>) {
    if (disabled || !ref.current) return
    const rect = ref.current.getBoundingClientRect()
    const px = (e.clientX - rect.left) / rect.width - 0.5
    const py = (e.clientY - rect.top) / rect.height - 0.5
    const rx = (-py * maxDeg * 2).toFixed(2)
    const ry = (px * maxDeg * 2).toFixed(2)
    const sx = Math.round(6 - px * 6)
    const sy = Math.round(6 - py * 6)
    setTransform(`perspective(800px) rotateX(${rx}deg) rotateY(${ry}deg) translateZ(2px)`)
    setShadow(`${sx}px ${sy}px 0 #0A0A0A`)
  }

  function handleLeave() {
    setTransform('')
    setShadow('')
  }

  return (
    <div
      ref={ref}
      className={`tilt-3d ${className}`.trim()}
      onMouseMove={handleMove}
      onMouseLeave={handleLeave}
      style={disabled ? undefined : { transform, boxShadow: shadow || undefined }}
    >
      {children}
    </div>
  )
}
