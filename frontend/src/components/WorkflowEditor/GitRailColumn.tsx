import React from 'react'
import type { ActiveRail } from './stepTree'

export const RAIL_BASE_X = 9
export const RAIL_PITCH = 14

export function getRailX(track: number): number {
  return RAIL_BASE_X + track * RAIL_PITCH
}

export function getRailColumnWidth(maxTrack: number): number {
  return Math.max(24, RAIL_BASE_X + maxTrack * RAIL_PITCH + 14)
}

interface StepRailProps {
  railWidth: number
  track: number
  railColor: string
  activeRails: ActiveRail[]
  isDashed?: boolean
  dotColor?: string
  isConnector?: boolean
  isFirstRoot?: boolean
  isLastRoot?: boolean
  hasChildrenOpen?: boolean
}

/**
 * Crisp Git-graph rail segment for a step row:
 * - Full-height vertical SVG renders continuous ancestor & current tracks without distortion.
 * - Fixed-height centered SVG renders a perfectly circular node dot & horizontal connector arm into the card!
 */
export const StepRailCell: React.FC<StepRailProps> = ({
  railWidth,
  track,
  railColor,
  activeRails,
  isDashed = false,
  dotColor,
  isConnector = false,
  isFirstRoot = false,
  isLastRoot = false,
}) => {
  const ownX = getRailX(track)
  const resolvedDot = dotColor || (track === 0 ? '#94a3b8' : railColor)

  return (
    <div className="relative shrink-0 select-none pointer-events-none" style={{ width: railWidth }}>
      {/* Continuous Vertical Rails (stretch cleanly to row height) */}
      <svg className="absolute inset-0 w-full h-full overflow-visible" aria-hidden="true">
        {activeRails.map((r) => {
          const x = getRailX(r.track)
          const isTrunk = r.track === 0
          const y1 = isTrunk && isFirstRoot ? '50%' : '0%'
          const y2 = isTrunk && isLastRoot ? '50%' : '100%'
          return (
            <line
              key={r.track}
              x1={x}
              y1={y1}
              x2={x}
              y2={y2}
              stroke={r.color}
              strokeWidth={r.track === track ? 1.75 : 1.35}
              strokeOpacity={r.track === track ? 0.9 : 0.55}
              strokeDasharray={r.dashed ? '3 3' : undefined}
            />
          )
        })}
      </svg>

      {/* Perfectly Circular Node Dot + Horizontal Arm into Card */}
      <svg
        width={railWidth}
        height={20}
        viewBox={`0 0 ${railWidth} 20`}
        className="absolute left-0 top-1/2 -translate-y-1/2 overflow-visible"
        aria-hidden="true"
      >
        {isConnector ? (
          <>
            <line
              x1={ownX}
              y1={10}
              x2={railWidth - 1}
              y2={10}
              stroke={railColor}
              strokeWidth={1.25}
              strokeDasharray="2.5 2.5"
              strokeOpacity={0.8}
            />
            <circle cx={ownX} cy={10} r={2.5} fill="#ffffff" stroke={resolvedDot} strokeWidth={1.5} />
          </>
        ) : (
          <>
            <line
              x1={ownX + 3.5}
              y1={10}
              x2={railWidth - 1}
              y2={10}
              stroke={track === 0 ? '#cbd5e1' : railColor}
              strokeWidth={1.5}
              strokeDasharray={isDashed ? '3 2.5' : undefined}
              strokeOpacity={0.85}
            />
            <circle cx={ownX} cy={10} r={3.5} fill="#ffffff" stroke={resolvedDot} strokeWidth={1.85} />
          </>
        )}
      </svg>
    </div>
  )
}

interface BranchCurveProps {
  railWidth: number
  fromTrack: number
  toTrack: number
  railColor: string
  activeRails: ActiveRail[]
  isDashed?: boolean
  kind: 'fork' | 'merge'
}

/**
 * Smooth fixed-height (28px) Git-branch fork (`╭`) or merge (`╰`) bezier curve.
 */
export const BranchCurveRail: React.FC<BranchCurveProps> = ({
  railWidth,
  fromTrack,
  toTrack,
  railColor,
  activeRails,
  isDashed = false,
  kind,
}) => {
  const xFrom = getRailX(fromTrack)
  const xTo = getRailX(toTrack)
  const h = 28

  return (
    <div className="relative shrink-0 select-none pointer-events-none" style={{ width: railWidth, height: h }}>
      <svg width={railWidth} height={h} viewBox={`0 0 ${railWidth} ${h}`} className="block overflow-visible" aria-hidden="true">
        {/* Continuous pass-through parent rails */}
        {activeRails.map((r) => {
          const x = getRailX(r.track)
          return (
            <line
              key={r.track}
              x1={x}
              y1={0}
              x2={x}
              y2={h}
              stroke={r.color}
              strokeWidth={1.35}
              strokeOpacity={0.55}
              strokeDasharray={r.dashed ? '3 3' : undefined}
            />
          )
        })}

        {/* Smooth Git Fork or Merge Bezier */}
        {xFrom !== xTo ? (
          <path
            d={`M ${xFrom} 0 C ${xFrom} ${h * 0.52}, ${xTo} ${h * 0.48}, ${xTo} ${h}`}
            fill="none"
            stroke={railColor}
            strokeWidth={1.75}
            strokeDasharray={isDashed ? '3 3' : undefined}
            strokeLinecap="round"
          />
        ) : (
          <line
            x1={xTo}
            y1={0}
            x2={xTo}
            y2={h}
            stroke={railColor}
            strokeWidth={1.75}
            strokeDasharray={isDashed ? '3 3' : undefined}
          />
        )}

        {/* Small horizontal tick linking curve midpoint to branch header/footer strip */}
        {kind === 'fork' && (
          <line
            x1={xTo}
            y1={h * 0.65}
            x2={railWidth - 2}
            y2={h * 0.65}
            stroke={railColor}
            strokeWidth={1.25}
            strokeOpacity={0.45}
            strokeDasharray={isDashed ? '2.5 2.5' : undefined}
          />
        )}
        {kind === 'merge' && (
          <line
            x1={xFrom}
            y1={h * 0.35}
            x2={railWidth - 2}
            y2={h * 0.35}
            stroke={railColor}
            strokeWidth={1.25}
            strokeOpacity={0.4}
            strokeDasharray={isDashed ? '2.5 2.5' : undefined}
          />
        )}
      </svg>
    </div>
  )
}
