import { Component, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Canvas, useFrame } from '@react-three/fiber'
import { Edges } from '@react-three/drei'
import * as THREE from 'three'
import { theme } from '../../theme'

class WebGLErrorBoundary extends Component<{ fallback: ReactNode; children: ReactNode }, { hasError: boolean }> {
  state = { hasError: false }
  static getDerivedStateFromError() {
    return { hasError: true }
  }
  render() {
    return this.state.hasError ? this.props.fallback : this.props.children
  }
}

function BrutalistBlocks({ pointer }: { pointer: React.MutableRefObject<{ x: number; y: number }> }) {
  const groupRef = useRef<THREE.Group>(null)
  const cashRef = useRef<THREE.Mesh>(null)
  const shareRef = useRef<THREE.Mesh>(null)

  const boxGeo = useMemo(() => new THREE.BoxGeometry(1.55, 0.72, 1.15), [])
  const baseGeo = useMemo(() => new THREE.BoxGeometry(2.1, 0.36, 1.5), [])

  const cashMat = useMemo(() => new THREE.MeshBasicMaterial({ color: theme.colors.accentGreen }), [])
  const shareMat = useMemo(() => new THREE.MeshBasicMaterial({ color: theme.colors.accentYellow }), [])
  const baseMat = useMemo(() => new THREE.MeshBasicMaterial({ color: theme.colors.ink }), [])
  const accentMat = useMemo(() => new THREE.MeshBasicMaterial({ color: theme.colors.accentBlue }), [])

  useEffect(() => {
    return () => {
      boxGeo.dispose()
      baseGeo.dispose()
      cashMat.dispose()
      shareMat.dispose()
      baseMat.dispose()
      accentMat.dispose()
    }
  }, [boxGeo, baseGeo, cashMat, shareMat, baseMat, accentMat])

  useFrame((state, delta) => {
    if (!groupRef.current) return
    const t = state.clock.getElapsedTime()
    // Slow idle rotation + mouse parallax
    const targetY = pointer.current.x * 0.45 + Math.sin(t * 0.45) * 0.22
    const targetX = pointer.current.y * 0.25 + 0.18
    groupRef.current.rotation.y = THREE.MathUtils.lerp(groupRef.current.rotation.y, targetY, Math.min(1, delta * 4))
    groupRef.current.rotation.x = THREE.MathUtils.lerp(groupRef.current.rotation.x, targetX, Math.min(1, delta * 4))

    if (cashRef.current && shareRef.current) {
      cashRef.current.position.y = 0.05 + Math.sin(t * 1.4) * 0.05
      shareRef.current.position.y = 0.92 + Math.cos(t * 1.4) * 0.05
    }
  })

  return (
    <group ref={groupRef} position={[0, -0.25, 0]}>
      {/* Base Ledger Slab */}
      <mesh geometry={baseGeo} material={baseMat} position={[0, -0.58, 0]}>
        <Edges color={theme.colors.accentYellow} threshold={15} lineWidth={2} />
      </mesh>

      {/* Cash Block */}
      <mesh ref={cashRef} geometry={boxGeo} material={cashMat} position={[-0.18, 0.05, 0]} rotation={[0, 0.14, 0]}>
        <Edges color={theme.colors.ink} threshold={15} lineWidth={3} />
      </mesh>

      {/* Share Block */}
      <mesh ref={shareRef} geometry={boxGeo} material={shareMat} position={[0.2, 0.92, 0.05]} rotation={[0, -0.18, 0]}>
        <Edges color={theme.colors.ink} threshold={15} lineWidth={3} />
      </mesh>

      {/* Small Verification Cube */}
      <mesh material={accentMat} position={[1.15, 0.45, -0.2]} rotation={[0.3, 0.5, 0]}>
        <boxGeometry args={[0.42, 0.42, 0.42]} />
        <Edges color={theme.colors.ink} threshold={15} lineWidth={2.5} />
      </mesh>
    </group>
  )
}

export function HeroStaticFallback() {
  return (
    <div className="hero-3d-fallback" aria-label="Cash and share settlement blocks">
      <div className="hero-block-static hero-block-static--cash">₹ CASH BLOCK</div>
      <div className="hero-block-static hero-block-static--share">SHARES BLOCK</div>
    </div>
  )
}

export default function HeroLedgerScene() {
  const containerRef = useRef<HTMLDivElement>(null)
  const pointer = useRef({ x: 0, y: 0 })
  const [visible, setVisible] = useState(true)
  const [tabActive, setTabActive] = useState(() =>
    typeof document !== 'undefined' ? document.visibilityState === 'visible' : true
  )
  const [webglLost, setWebglLost] = useState(false)

  const webglSupported = useMemo(() => {
    if (typeof window === 'undefined') return false
    try {
      const canvas = document.createElement('canvas')
      return Boolean(window.WebGLRenderingContext && (canvas.getContext('webgl2') || canvas.getContext('webgl')))
    } catch {
      return false
    }
  }, [])

  useEffect(() => {
    const onVisibility = () => setTabActive(document.visibilityState === 'visible')
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
  }, [])

  useEffect(() => {
    if (!containerRef.current || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(
      ([entry]) => setVisible(entry.isIntersecting),
      { threshold: 0.05 }
    )
    observer.observe(containerRef.current)
    return () => observer.disconnect()
  }, [])

  if (!webglSupported || webglLost) {
    return <HeroStaticFallback />
  }

  const active = visible && tabActive

  return (
    <div
      ref={containerRef}
      style={{ width: '100%', height: '100%', position: 'relative' }}
      onMouseMove={(e) => {
        const rect = e.currentTarget.getBoundingClientRect()
        pointer.current.x = ((e.clientX - rect.left) / rect.width - 0.5) * 2
        pointer.current.y = ((e.clientY - rect.top) / rect.height - 0.5) * 2
      }}
      onMouseLeave={() => {
        pointer.current.x = 0
        pointer.current.y = 0
      }}
    >
      <WebGLErrorBoundary fallback={<HeroStaticFallback />}>
        <Canvas
          dpr={[1, 2]}
          frameloop={active ? 'always' : 'never'}
          camera={{ position: [0, 0.35, 4.1], fov: 42 }}
          gl={{ antialias: true, powerPreference: 'low-power' }}
          onCreated={({ gl }) => {
            gl.domElement.addEventListener('webglcontextlost', (e) => {
              e.preventDefault()
              setWebglLost(true)
            })
          }}
        >
          <color attach="background" args={[theme.colors.surface]} />
          <BrutalistBlocks pointer={pointer} />
        </Canvas>
      </WebGLErrorBoundary>
      <span className="hero-3d-caption">LEDGER BLOCKS · CASH + SHARES</span>
    </div>
  )
}
