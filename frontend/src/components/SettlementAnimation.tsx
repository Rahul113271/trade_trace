import { AnimatePresence, motion } from 'framer-motion'
import { useReducedMotion } from '../hooks/useMotionPreferences'
import { StatusSticker } from './StatusSticker'

export type SettlementAnimState = {
  key: number
  outcome: 'settled' | 'shortfall'
  label: string
} | null

export function SettlementAnimation({ state }: { state: SettlementAnimState }) {
  const reducedMotion = useReducedMotion()

  return (
    <div aria-live="polite">
      <AnimatePresence mode="wait">
        {state && (
          <motion.div
            key={state.key}
            className="settlement-stage"
            initial={reducedMotion ? { opacity: 1 } : { opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: reducedMotion ? 0 : 0.2 }}
          >
            <div className="settlement-stage-header">
              <span>DVP LEDGER EXCHANGE · {state.label}</span>
              <StatusSticker
                status={state.outcome === 'settled' ? 'settled' : 'shortfall'}
                label={state.outcome === 'settled' ? 'SETTLED' : 'SHORTFALL'}
              />
            </div>

            {state.outcome === 'settled' ? (
              <div className="settlement-stage-track">
                <motion.div
                  className="settlement-block settlement-block--cash"
                  initial={reducedMotion ? false : { x: 0, rotateY: 0 }}
                  animate={
                    reducedMotion
                      ? { x: 0 }
                      : { x: [0, 96, 96], rotateY: [0, 180, 360], scale: [1, 1.06, 1] }
                  }
                  transition={{ duration: 1.05, ease: 'easeInOut' }}
                >
                  BUYER CASH → SELLER
                </motion.div>
                <motion.div
                  className="settlement-block settlement-block--share"
                  initial={reducedMotion ? false : { x: 0, rotateY: 0 }}
                  animate={
                    reducedMotion
                      ? { x: 0 }
                      : { x: [0, -96, -96], rotateY: [0, -180, -360], scale: [1, 1.06, 1] }
                  }
                  transition={{ duration: 1.05, ease: 'easeInOut' }}
                >
                  SELLER SHARES → BUYER
                </motion.div>
              </div>
            ) : (
              <div className="settlement-stage-track">
                <motion.div
                  className="settlement-block settlement-block--shortfall"
                  initial={reducedMotion ? false : { x: 0 }}
                  animate={
                    reducedMotion
                      ? { x: 0 }
                      : { x: [0, 26, -18, 14, -8, 0], rotateZ: [0, 2, -2, 1, 0] }
                  }
                  transition={{ duration: 0.72, ease: 'easeOut' }}
                >
                  TRANSFER REJECTED · RESOURCES INSUFFICIENT
                </motion.div>
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
