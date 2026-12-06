# TradeTrace Neo-Brutalist UI Design System

## 1. Design Tokens

Defined in [`frontend/src/theme.ts`](../frontend/src/theme.ts) and mirrored as CSS custom properties in [`frontend/src/style.css`](../frontend/src/style.css):

| Token | Value | Usage |
|---|---|---|
| `--bg` | `#FFF8E7` | Cream/off-white workspace canvas |
| `--surface` | `#FFFFFF` | Cards, inputs, tables |
| `--ink` | `#0A0A0A` | Primary text, 3px borders, 0-blur offset shadows |
| `--muted` | `#3F3F46` | High-contrast secondary labels (WCAG AA) |
| `--accent-green` | `#00C27A` | Settled, matched, balanced, primary CTA |
| `--accent-yellow` | `#FFD93D` | Open/pending, table headers, eyebrow tags |
| `--accent-red` | `#FF5A5F` | Shortfall, mismatch, error alerts |
| `--accent-blue` | `#4D7CFF` | Info tiles, environment badge, focus rings |
| `--sidebar-bg` | `#0A0A0A` | Solid black left navigation rail |
| `--border` | `3px solid #0A0A0A` | Cards, buttons, inputs, panels |
| `--shadow-md` | `6px 6px 0 #0A0A0A` | Default hard offset shadow (0px blur) |

### Typography
- **Display headings:** `Space Grotesk` (700), tight letter-spacing (`-0.03em` to `-0.04em`).
- **Body:** `DM Sans` (400 / 500 / 700).
- **Financial amounts, IDs, timestamps:** `JetBrains Mono` with `tabular-nums`.

## 2. Reusable Presentational Components

All new UI primitives in `frontend/src/components/` are purely presentational and contain zero role or API logic:

- `BrutalCard`: Hard-bordered (`3px solid #0A0A0A`) surface with `6px 6px 0 #0A0A0A` shadow.
- `BrutalButton`: Variants (`primary`, `secondary`, `warning`, `danger`) with hover lift (`-2px, -2px`) and `:active` press-down (`+4px, +4px`, shadow collapse).
- `StatusSticker`: Bordered sticker chip rotated `-2deg` to `1.5deg`; always pairs an icon (`CheckCircle2`, `Clock`, `AlertTriangle`, `Info`) with text so status is never conveyed by color alone.
- `BrutalTable`: Bold `#FFD93D` header row, `2px` row dividers, and inset row hover indicator.
- `StatTile`: KPI card wrapped in `Tilt3D` with `requestAnimationFrame` count-up for numeric metrics.
- `Tilt3D`: Cursor-tracking CSS 3D perspective (`rotateX`/`rotateY` capped at `6°`) with dynamically shifting hard offset shadow; disabled on mobile (`<= 760px`) and `prefers-reduced-motion`.
- `SettlementAnimation`: `aria-live="polite"` DvP exchange feedback (`< 1.5s` cash/share block swap + `SETTLED` stamp on success; `< 1s` horizontal shake + `SHORTFALL` tag on insufficient resources).
- `HeroLedgerScene` + `HeroStaticFallback`: Lazy-loaded React Three Fiber scene of stacked flat-shaded cash/share blocks with `<Edges>` black outlines and mouse parallax.

## 3. Animation, Performance & Accessibility Rules

1. **Lazy 3D Code-Splitting:** `HeroLedgerScene` is loaded via `React.lazy` + `Suspense` with `HeroStaticFallback` isolated in its own module. The `three` + `@react-three/fiber` + `@react-three/drei` chunk (`960.29 kB` / `258.43 kB` gzip) is never downloaded on mobile or when `prefers-reduced-motion` is enabled.
2. **GPU & Battery Safeguards:** DPR is capped at `2` (`dpr={[1, 2]}`); `frameloop` switches to `"never"` when `document.visibilityState === 'hidden'` or when scrolled out of view (`IntersectionObserver`); geometries and materials are disposed on unmount; WebGL context loss falls back cleanly to `HeroStaticFallback`.
3. **Reduced Motion:** `useReducedMotion()` and `@media (prefers-reduced-motion: reduce)` disable 3D canvas rendering, `Tilt3D`, KPI count-up, route transitions, and reconciliation stamps.
4. **Accessibility:** High-contrast `3px solid #4D7CFF` focus rings (`outline-offset: 3px`), `role="alert"` / `role="status"` / `aria-live="polite"` feedback, and text+icon status stickers.
