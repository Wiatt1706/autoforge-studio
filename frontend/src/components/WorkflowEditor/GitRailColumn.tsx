import React from 'react'
import type { ActiveRail } from './stepTree'

export const RAIL_BASE_X = 9
export const RAIL_PITCH = 16
export const RAIL_ARM = 10
/** Width of the left line-number gutter (kept tight so deep numbers still fit) */
export const FLOW_GUTTER_W = 46

export function getRailX(track: number): number {
  return RAIL_BASE_X + track * RAIL_PITCH
}

/**
 * Width of the rail column for a row at `depth`.
 * Cards are indented by depth so nesting is readable, while depth-0 rows keep a fixed
 * left edge that never moves when deeper branches are expanded or collapsed.
 */
export function getRailIndent(depth: number): number {
  return getRailX(depth) + RAIL_ARM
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
  breakpoint?: boolean
  isActive?: boolean
  onToggleBreakpoint?: () => void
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
  breakpoint = false,
  isActive = false,
  onToggleBreakpoint,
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
              x2={railWidth}
              y2={10}
              stroke={track === 0 ? '#cbd5e1' : railColor}
              strokeWidth={1.5}
              strokeDasharray={isDashed ? '3 2.5' : undefined}
              strokeOpacity={0.85}
            />

            {/* Rail node doubles as the breakpoint / execution state handle */}
            <g
              className={onToggleBreakpoint ? 'pointer-events-auto cursor-pointer' : undefined}
              onClick={
                onToggleBreakpoint
                  ? (e) => {
                      e.stopPropagation()
                      onToggleBreakpoint()
                    }
                  : undefined
              }
              role={onToggleBreakpoint ? 'button' : undefined}
            >
              {onToggleBreakpoint && (
                <circle cx={ownX} cy={10} r={7.5} className="fill-[#dbeafe] opacity-0 hover:opacity-100 transition-opacity" />
              )}
              {isActive && !breakpoint && (
                <circle cx={ownX} cy={10} r={6.5} fill="#2563eb" fillOpacity={0.12} stroke="#93c5fd" strokeWidth={1} />
              )}
              {breakpoint && (
                <circle cx={ownX} cy={10} r={5.8} fill="none" stroke="#fca5a5" strokeWidth={1.25} />
              )}
              <circle
                cx={ownX}
                cy={10}
                r={3.5}
                fill={breakpoint ? '#dc2626' : '#ffffff'}
                stroke={breakpoint ? '#fecaca' : resolvedDot}
                strokeWidth={breakpoint ? 2 : 1.85}
              />
            </g>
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
 * Fixed-height (28px) straight elbow connector for branch fork (`╭`) / merge (`╰`).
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

        {/* Plain diagonal: one straight segment from the parent track to the branch track */}
        {xFrom !== xTo ? (
          <line
            x1={xFrom}
            y1={0}
            x2={xTo}
            y2={h}
            stroke={railColor}
            strokeWidth={1.75}
            strokeDasharray={isDashed ? '3 3' : undefined}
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
      </svg>
    </div>
  )
}
