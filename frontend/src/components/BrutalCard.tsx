import type { ReactNode } from 'react'

type BrutalCardProps = {
  children: ReactNode
  className?: string
  as?: 'section' | 'div' | 'form'
  style?: React.CSSProperties
}

export function BrutalCard({ children, className = '', as: Tag = 'section', style }: BrutalCardProps) {
  return (
    <Tag className={`panel brutal-card ${className}`.trim()} style={style}>
      {children}
    </Tag>
  )
}
