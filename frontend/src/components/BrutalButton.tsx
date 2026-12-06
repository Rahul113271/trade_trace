import type { ButtonHTMLAttributes, ReactNode } from 'react'

type BrutalButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'warning' | 'danger'
  full?: boolean
  children: ReactNode
}

export function BrutalButton({
  variant = 'primary',
  full = false,
  className = '',
  children,
  ...rest
}: BrutalButtonProps) {
  return (
    <button
      className={`brutal-btn brutal-btn--${variant} ${full ? 'full' : ''} ${className}`.trim()}
      {...rest}
    >
      {children}
    </button>
  )
}
