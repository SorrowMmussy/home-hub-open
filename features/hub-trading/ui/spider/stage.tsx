// The canvas stage. It owns the requestAnimationFrame loop (stopped when the tab is hidden, the stage is
// scrolled away, motion is reduced or paused), sizes the canvas to its box at devicePixelRatio (less when
// the device cannot keep up), and shows a small tooltip for the bubble or cluster under the pointer.
// All drawing lives in engine/render.ts.
import { useEffect, useRef, useState, type PointerEvent, type RefObject } from 'react'
import type { CrawlState } from './engine/crawl'
import { hitWorld, toScreen, toWorld } from './engine/layout'
import { canvasDpr, framePlan, newPacer, pace, type FramePlan } from './engine/motion'
import { Renderer, sourceCaption } from './engine/render'
import type { SpiderScene } from './engine/scene'
import { shortReason } from './engine/show'

type Props = {
  scene: SpiderScene
  state: CrawlState
  reduced: boolean
  paused: boolean
  /** Receives "t 5.74 · frame 98130" about 6 times a second (written straight to the DOM). */
  telemetry?: RefObject<HTMLSpanElement>
}

type Hover = { kind: 'source' | 'family'; name: string; title: string; lines: string[]; x: number; y: number; flip: boolean }

type Controls = { setPlan: (reduced: boolean, paused: boolean) => void; redraw: () => void }

export function SpiderStage({ scene, state, reduced, paused, telemetry }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const controls = useRef<Controls | null>(null)
  const [hover, setHover] = useState<Hover | null>(null)
  const noteRef = useRef<HTMLParagraphElement>(null)

  useEffect(() => {
    const canvas = canvasRef.current
    const wrap = wrapRef.current
    if (!canvas || !wrap) return
    const ctx = (() => {
      try {
        return canvas.getContext('2d', { alpha: false })
      } catch {
        return null
      }
    })()
    if (!ctx) {
      // No 2D canvas (very old browser, or a test DOM): the panels carry the same information.
      if (noteRef.current) noteRef.current.hidden = false
      return
    }
    const renderer = new Renderer(ctx, scene)
    const pacer = newPacer(canvasDpr(window.devicePixelRatio))
    let raf = 0
    let last = 0
    let frames = 0
    let plan: FramePlan = 'sleep'
    let visible = !document.hidden
    let onScreen = true
    let motion = { reduced, paused }

    const drawNow = () => renderer.draw(scene.time, motion.reduced)

    const frame = (now: number) => {
      raf = 0
      const dt = last ? now - last : 16.7
      // Only breathing: 30 fps is plenty and halves the work.
      const calm = scene.isCalm()
      if (last && dt < 30 && calm) {
        if (plan === 'animate') raf = requestAnimationFrame(frame)
        return
      }
      last = now
      scene.tick(dt)
      renderer.draw(scene.time, false)
      frames++
      // Too slow for this many pixels (or fast again): change the canvas resolution. (Frames held
      // back on purpose while it is calm do not count.)
      if (!calm && pace(pacer, dt)) resize()
      if (telemetry?.current && frames % 10 === 0) {
        telemetry.current.textContent = `t ${scene.time.toFixed(2)} · frame ${frames}`
      }
      // For a perf probe: the pixel ratio in use and the creature's script time (update + draw).
      if (frames % 30 === 0) canvas.dataset.perf = `dpr ${pacer.dpr} · creature ${(scene.creatureMs + renderer.creatureMs).toFixed(2)} ms`
      if (plan === 'animate') raf = requestAnimationFrame(frame)
    }

    const update = () => {
      const next = framePlan({ reduced: motion.reduced, paused: motion.paused, visible, onScreen })
      plan = next
      if (next === 'animate') {
        if (!raf) {
          last = 0
          raf = requestAnimationFrame(frame)
        }
      } else {
        if (raf) cancelAnimationFrame(raf)
        raf = 0
        if (next === 'still') drawNow()
      }
    }

    // The news wire lies over the right of the stage on wide screens: the camera keeps clear of it.
    const reserve = (w: number) => {
      const wire = wrap.parentElement?.querySelector('.sp-wire')
      const over = wire instanceof HTMLElement && getComputedStyle(wire).position === 'absolute'
      return { top: 0, right: over ? Math.max(0, w - wire.offsetLeft + 8) : 0 }
    }

    const resize = () => {
      const w = Math.max(1, Math.round(wrap.clientWidth))
      const h = Math.max(1, Math.round(wrap.clientHeight))
      const cap = canvasDpr(window.devicePixelRatio)
      if (cap !== pacer.cap) {
        pacer.cap = cap
        pacer.dpr = cap
      }
      const dpr = pacer.dpr
      const pw = Math.round(w * dpr)
      const ph = Math.round(h * dpr)
      if (canvas.width !== pw || canvas.height !== ph) {
        canvas.width = pw
        canvas.height = ph
      }
      scene.resize(w, h, reserve(w))
      renderer.resize(w, h, dpr)
      drawNow()
    }

    resize()
    update()

    let resizeRaf = 0
    const ro =
      typeof ResizeObserver === 'function'
        ? new ResizeObserver(() => {
            cancelAnimationFrame(resizeRaf)
            resizeRaf = requestAnimationFrame(resize)
          })
        : null
    ro?.observe(wrap)
    const io =
      typeof IntersectionObserver === 'function'
        ? new IntersectionObserver((entries) => {
            onScreen = entries.some((e) => e.isIntersecting)
            update()
          })
        : null
    io?.observe(wrap)
    const onVisibility = () => {
      visible = !document.hidden
      update()
    }
    document.addEventListener('visibilitychange', onVisibility)
    // Still frames follow the crawl state (reduced motion, paused): redraw when it changes.
    const unsubscribe = scene.subscribe(() => {
      if (plan !== 'animate') drawNow()
    })

    controls.current = {
      setPlan(r, p) {
        motion = { reduced: r, paused: p }
        update()
      },
      redraw() {
        if (plan !== 'animate') drawNow()
      },
    }

    return () => {
      controls.current = null
      if (raf) cancelAnimationFrame(raf)
      cancelAnimationFrame(resizeRaf)
      ro?.disconnect()
      io?.disconnect()
      unsubscribe()
      document.removeEventListener('visibilitychange', onVisibility)
    }
    // The loop reads reduced/paused through controls.setPlan; it is created once per scene.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scene, telemetry])

  useEffect(() => {
    scene.setReduced(reduced)
    scene.setPaused(paused)
    controls.current?.setPlan(reduced, paused)
  }, [scene, reduced, paused])

  const hitAt = (event: PointerEvent<HTMLCanvasElement>) => {
    const rect = event.currentTarget.getBoundingClientRect()
    const view = scene.currentView()
    const p = toWorld(view, scene.viewport, event.clientX - rect.left, event.clientY - rect.top)
    return { hit: hitWorld(scene.world, p.x, p.y, 8 / view.zoom), view }
  }

  const onPointerMove = (event: PointerEvent<HTMLCanvasElement>) => {
    const { hit, view } = hitAt(event)
    const key = hit ? (hit.kind === 'bubble' ? `s:${hit.bubble.name}` : `f:${hit.cluster.id}`) : null
    const had = hover ? `${hover.kind === 'source' ? 's' : 'f'}:${hover.name}` : null
    if (key === had) return
    scene.setHighlight(hit?.kind === 'bubble' ? hit.bubble.name : null)
    controls.current?.redraw()
    if (!hit) {
      setHover(null)
      return
    }
    const vp = scene.viewport
    if (hit.kind === 'bubble') {
      const s = toScreen(view, vp, hit.bubble.x, hit.bubble.y)
      const src = state.sources[hit.bubble.name]
      const lines = [sourceCaption(src, Date.now()), hit.cluster.label]
      if (src?.reason && shortReason(src.reason) !== src.reason) lines.push(src.reason)
      if (src?.host) lines.push(src.host)
      setHover({ kind: 'source', name: hit.bubble.name, title: hit.bubble.name, lines, x: s.x, y: s.y + 22, flip: s.x > vp.width * 0.66 })
    } else {
      const c = hit.cluster
      const s = toScreen(view, vp, c.x, c.y)
      const stats = scene.familyStats(c.id)
      setHover({
        kind: 'family',
        name: c.id,
        title: c.label,
        lines: [`${stats.sources} source${stats.sources === 1 ? '' : 's'} · ${stats.items} items`, c.sources.join(' · ')],
        x: s.x,
        y: s.y + c.r * view.zoom * 0.5,
        flip: s.x > vp.width * 0.66,
      })
    }
  }
  const onPointerLeave = () => {
    scene.setHighlight(null)
    controls.current?.redraw()
    setHover(null)
  }
  const onClick = (event: PointerEvent<HTMLCanvasElement>) => {
    const { hit } = hitAt(event)
    scene.peekAt(hit ? hit.cluster.id : null)
  }

  return (
    <div ref={wrapRef} className="sp-stage" data-testid="spider-stage">
      <canvas
        ref={canvasRef}
        className="sp-canvas"
        role="img"
        aria-label={`Crawl map: a spider in a galaxy of ${scene.world.clusters.length} clusters of sources (${state.order.length} sources). The same details are in the crawl log and the source table below.`}
        onPointerMove={onPointerMove}
        onPointerLeave={onPointerLeave}
        onClick={onClick}
      />
      <p ref={noteRef} className="sp-stage-note" hidden>
        This browser cannot draw the crawl map. The panels below show the same crawl.
      </p>
      {hover && (
        <div
          className="sp-tip"
          style={{ left: hover.x, top: hover.y, transform: hover.flip ? 'translateX(-100%)' : 'translateX(-50%)' }}
          aria-hidden="true"
        >
          <strong>{hover.title}</strong>
          {hover.lines.map((line, i) => (
            <span key={i} className={i === 0 ? undefined : 'sp-dim'}>
              {line}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
