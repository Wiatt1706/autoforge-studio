import React from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import type { ActiveRail } from './stepTree'

export const RAIL_BASE_X = 6
export const RAIL_PITCH = 16
export const RAIL_ARM = 12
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
  activeRails: ActiveRail[]
  expanded?: boolean
  onToggle?: () => void
}

export const StepRailCell: React.FC<StepRailProps> = ({
  railWidth, track, activeRails, expanded, onToggle,
}) => (
  <div className="relative shrink-0 select-none" style={{ width: railWidth }}>
    {activeRails.map((rail) => (
      <span key={rail.track} aria-hidden className="absolute inset-y-0 border-l"
        style={{ left: getRailX(rail.track), borderColor: rail.color,
          borderStyle: rail.dashed ? 'dashed' : 'solid' }} />
    ))}
    {onToggle && (
      <button type="button" aria-expanded={expanded}
        title={expanded ? '折叠嵌套步骤' : '展开嵌套步骤'}
        className="absolute top-1/2 -translate-y-1/2 grid place-items-center w-5 h-5 rounded-md bg-white text-slate-600 hover:bg-blue-50 hover:text-blue-700 focus-visible:ring-2"
        style={{ left: getRailX(track) - 10 }}
        onClick={(event) => { event.stopPropagation(); onToggle() }}>
        {expanded ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
      </button>
    )}
  </div>
)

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
