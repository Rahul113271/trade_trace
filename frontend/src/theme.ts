/**
 * Centralized Neo-Brutalist design tokens for TradeTrace.
 * Mirrors the CSS custom properties in src/style.css so 3D scenes,
 * Framer Motion variants, and DOM styles stay strictly synchronized.
 */
export const theme = {
  colors: {
    bg: '#FFF8E7',
    surface: '#FFFFFF',
    ink: '#0A0A0A',
    muted: '#3F3F46',
    accentGreen: '#00C27A',
    accentYellow: '#FFD93D',
    accentRed: '#FF5A5F',
    accentBlue: '#4D7CFF',
    sidebarBg: '#0A0A0A',
    sidebarText: '#F5F0E1',
    sidebarMuted: '#B8B2A3',
  },
  borders: {
    width: '3px',
    thin: '2px',
    style: '3px solid #0A0A0A',
    thinStyle: '2px solid #0A0A0A',
    radius: '0px',
  },
  shadows: {
    sm: '3px 3px 0 #0A0A0A',
    md: '6px 6px 0 #0A0A0A',
    lg: '8px 8px 0 #0A0A0A',
    none: '0px 0px 0 #0A0A0A',
  },
  spacing: {
    xs: '6px',
    sm: '12px',
    md: '18px',
    lg: '24px',
    xl: '36px',
  },
  motion: {
    fast: 0.16,
    normal: 0.28,
    settlementMaxMs: 1400,
    shortfallMaxMs: 900,
    maxTiltDeg: 6,
  },
} as const
