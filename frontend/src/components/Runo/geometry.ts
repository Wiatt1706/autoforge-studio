export type Stage = 'orb' | 'input' | 'panel' | 'editor' | 'inspector' | 'task'
export interface Point { x: number; y: number }
export interface Anchor extends Point { panel?: Point }
export interface Frame extends Point {
  width: number
  height: number
  open: number
  progress: number
  extra: number
}

export const clamp = (n: number, min: number, max: number) => Math.min(Math.max(n, min), max)

export function dockFrame(stage: Stage, anchor: Anchor, width: number, height: number, preferredHeight = 746): Frame {
  const space = width - 28
  const bar = Math.min(stage === 'task' ? 328 : 484, space)
  const chat = Math.min(452, space)
  const right = anchor.x >= width / 2
  const x = clamp(anchor.x, 44, width - 44)
  const y = clamp(anchor.y, 44, height - 44)
  const left = clamp(x - (right ? bar - 30 : 30), 14, width - bar - 14)
  if (stage === 'orb' || stage === 'input' || stage === 'task') {
    const open = stage !== 'orb'
    return { x: open ? left : x - 30, y: y - 30, width: open ? bar : 60, height: 60,
      open: Number(open), progress: 0, extra: 0 }
  }
  const maxWidth = stage === 'inspector' ? 1180 : stage === 'editor' ? 952 : chat
  const w = width >= 850 ? Math.min(maxWidth, space) : chat
  const h = Math.min(746, preferredHeight, height - 28)
  const panel = anchor.panel ?? { x: left + (right ? bar - chat : 0), y: y + 30 - h }
  return {
    x: clamp(panel.x - (right ? w - chat : 0), 14, width - w - 14),
    y: clamp(panel.y, 14, height - h - 14),
    width: w, height: h, open: 1, progress: 1, extra: w - chat,
  }
}

export function interpolate(from: Frame, to: Frame, t: number): Frame {
  const ease = 1 - (1 - t) ** 4 * (1 + 3 * t)
  const mix = (key: keyof Frame) => from[key] + (to[key] - from[key]) * ease
  return {
    x: mix('x'), y: mix('y'), width: mix('width'), height: mix('height'),
    open: mix('open'), progress: mix('progress'), extra: mix('extra'),
  }
}

// Build the physical hit region from the same geometry as the CSS, without
// measuring the DOM after changing it. The collapsed dock has a 6px inset.
export function physicalRect(frame: Frame, scale: number) {
  const { x, y, width, height, open, progress } = frame
  const inset = 6 * (1 - open)
  return [x + inset, y + inset, x + width - inset, y + height - inset, 60 - 8 * progress - 2 * inset]
    .map(value => Math.round(value * scale))
}
