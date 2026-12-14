import { useLayoutEffect, useMemo, useRef } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import type { FlowRow } from './stepTree'

export const FLOW_GUTTER_W = 48
const TRACK_PITCH = 18
const STROKE = 2
const TRUNK = '#c5cede'

function getRailX(track: number) {
  return 10 + track * TRACK_PITCH
}

export function getRailIndent(depth: number) {
  return getRailX(depth) + 12
}

type Span = { header: Extract<FlowRow, { kind: 'branch_header' }>; start: number; end: number }

// Headers and footers are nested, even for an empty lane or an inline component preview.
function branchSpans(rows: FlowRow[]) {
  const spans: Span[] = []
  const stack: Span[] = []
  let turn = 0
  for (const row of rows) {
    if (row.kind === 'branch_header') {
      const span = { header: row, start: turn++, end: -1 }
      spans.push(span)
      stack.push(span)
    } else if (row.kind === 'branch_footer') {
      const span = stack.pop()
      if (span) span.end = turn++
    }
  }
  return spans
}

function branchPath(parent: number, child: number, top: number, bottom: number) {
  // Vertical tangents at both ends of each bend keep the join smooth at any row height.
  const bend = Math.min(20, (bottom - top) / 2)
  const a = top + bend / 2
  const b = bottom - bend / 2
  return `M${parent} ${top} C${parent} ${a} ${child} ${a} ${child} ${top + bend} V${bottom - bend} C${child} ${b} ${parent} ${b} ${parent} ${bottom}`
}

/** One SVG path per branch. Resizing a card moves its joins without restarting any dashes. */
export function FlowRails({ rows }: { rows: FlowRow[] }) {
  const svgRef = useRef<SVGSVGElement>(null)
  const spans = useMemo(() => branchSpans(rows), [rows])
  const trunk = getRailX(0)
  const depth = spans.reduce((level, span) => Math.max(level, span.header.toTrack), 0)

  useLayoutEffect(() => {
    const svg = svgRef.current
    const host = svg?.parentElement
    if (!svg || !host || !spans.length) return
    const turns = host.querySelectorAll<HTMLElement>('[data-rail-turn]')
    const paths = svg.querySelectorAll<SVGPathElement>('path[data-branch]')
    const measure = () => {
      const positions = Array.from(turns, el => el.offsetTop + el.offsetHeight / 2)
      spans.forEach(({ header, start, end }, index) => {
        const d = branchPath(getRailX(header.fromTrack), getRailX(header.toTrack),
          positions[start] - 10, positions[end] + 10)
        if (paths[index].getAttribute('d') !== d) paths[index].setAttribute('d', d)
      })
    }
    measure()
    const observer = new ResizeObserver(measure)
    for (const row of host.children) if (row !== svg) observer.observe(row)
    return () => observer.disconnect()
  }, [spans])

  return <svg ref={svgRef} aria-hidden="true" className="af-flow-rails absolute top-0 pointer-events-none overflow-visible"
    style={{ left: FLOW_GUTTER_W, height: 'calc(100% - 20px)' }} width={getRailIndent(depth)} fill="none"
    strokeWidth={STROKE} strokeLinecap="round" strokeLinejoin="round">
    <line x1={trunk} x2={trunk} y1="14" y2="100%" stroke={TRUNK}/>
    {spans.map(({header}) => <path key={header.key} data-branch={header.branch}
      stroke={header.railColor} strokeDasharray={header.isDashed ? '4 5' : undefined}/>)}
    <circle cx={trunk} cy="100%" r={4} fill="#fff" stroke={TRUNK}/>
    <circle cx={trunk} cy={14} r={5} fill="#fff" stroke="#496bdf"/>
    <circle cx={trunk} cy={14} r={2} fill="#496bdf"/>
  </svg>
}

export function StepRailCell({ track, expanded, onToggle }: {
  track: number
  expanded?: boolean
  onToggle?: () => void
}) {
  const label = expanded ? '折叠嵌套步骤' : '展开嵌套步骤'
  return <div data-rail-cell className="relative shrink-0 select-none" style={{ width: getRailIndent(track) }}>
    {onToggle && <button type="button" aria-expanded={expanded} aria-label={label} title={label}
      className="absolute top-1/2 -translate-y-1/2 grid place-items-center size-[18px] rounded-[5px] border border-slate-200 bg-white text-slate-600 hover:border-blue-300 hover:text-blue-700 focus-visible:ring-2"
      style={{ left: getRailX(track) - 9 }}
      onClick={event => { event.stopPropagation(); onToggle() }}>
      {expanded ? <ChevronDown size={13}/> : <ChevronRight size={13}/>}
    </button>}
  </div>
}
