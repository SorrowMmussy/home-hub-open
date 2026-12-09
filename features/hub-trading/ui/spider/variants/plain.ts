// The plainest creature there can be: a dot of light that glides from cluster to cluster. It is what
// the page shows when no style is installed, what `?style=none` selects (the baseline the perf probe
// compares a style against), and the smallest complete example of the interface in types.ts.

import { damp, type Damped } from '../engine/camera'
import type { Box, Creature, DrawContext, Move, Point, ShowState, SpiderVariant } from './types'

const SIZE = 14
const REACH = 40

class Dot implements Creature {
  readonly size = SIZE
  readonly reach = REACH
  private px: Damped = { x: 0, v: 0 }
  private py: Damped = { x: 0, v: 0 }
  private move: Move | null = null
  private moveT = 0
  private goal: Point = { x: 0, y: 0 }
  private touched: (source: string) => void

  constructor(start: Point, touched: (source: string) => void) {
    this.px.x = this.goal.x = start.x
    this.py.x = this.goal.y = start.y
    this.touched = touched
  }

  get x(): number {
    return this.px.x
  }

  get y(): number {
    return this.py.x
  }

  update(dt: number, show: ShowState): void {
    for (const e of show.events) {
      if (e.kind === 'place') {
        this.px.x = this.goal.x = e.x
        this.py.x = this.goal.y = e.y
        this.px.v = this.py.v = 0
        this.move = null
      } else if (e.kind === 'depart') {
        this.move = e.move
        this.moveT = 0
      } else if (e.kind === 'arrive') {
        this.move = null
      } else if (e.kind === 'touch') {
        // Hover next to the bubble; it counts as reached at once.
        this.goal.x = e.bubble.x + (e.cluster.x - e.bubble.x) * 0.25
        this.goal.y = e.bubble.y + (e.cluster.y - e.bubble.y) * 0.25
        this.touched(e.source)
      }
    }
    const move = this.move
    if (move) {
      // Along the way-points at an even pace, to be there a little before the move's time is up.
      this.moveT += dt * 1000
      const path = move.path
      let total = 0
      for (let i = 1; i < path.length; i++) total += Math.hypot((path[i] as Point).x - (path[i - 1] as Point).x, (path[i] as Point).y - (path[i - 1] as Point).y)
      let left = total * Math.min(1, this.moveT / Math.max(1, move.ms * 0.8))
      let at = path[0] as Point
      this.goal.x = at.x
      this.goal.y = at.y
      for (let i = 1; i < path.length; i++) {
        const next = path[i] as Point
        const d = Math.hypot(next.x - at.x, next.y - at.y)
        const k = d > 0 ? Math.min(1, left / d) : 1
        this.goal.x = at.x + (next.x - at.x) * k
        this.goal.y = at.y + (next.y - at.y) * k
        left -= d
        if (left <= 0) break
        at = next
      }
    }
    damp(this.px, this.goal.x, 9, dt)
    damp(this.py, this.goal.y, 9, dt)
  }

  draw(g: CanvasRenderingContext2D, camera: DrawContext): void {
    const r = Math.max(SIZE * 0.5, 4 * camera.px)
    g.globalCompositeOperation = 'lighter'
    g.globalAlpha = 0.25
    g.fillStyle = '#35e8d3'
    g.beginPath()
    g.arc(this.x, this.y, r * 2.2, 0, Math.PI * 2)
    g.fill()
    g.globalAlpha = 1
    g.fillStyle = '#c8fff6'
    g.beginPath()
    g.arc(this.x, this.y, r, 0, Math.PI * 2)
    g.fill()
  }

  bounds(out: Box): Box {
    out.minX = this.x - SIZE
    out.maxX = this.x + SIZE
    out.minY = this.y - SIZE
    out.maxY = this.y + SIZE
    return out
  }

  still(): boolean {
    return Math.hypot(this.px.v, this.py.v) < 0.5
  }
}

export const plainSpider: SpiderVariant = {
  id: 'none',
  name: 'Plain dot',
  description: 'No creature, only a dot of light: the baseline a style is measured against.',
  createSpider: (ctx) => new Dot(ctx.start, ctx.touched),
}
