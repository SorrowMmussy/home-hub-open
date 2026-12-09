import {
  Button,
  ErrorState,
  Icon,
  IconButton,
  Notice,
  Sheet,
  SheetSection,
  SkeletonRows,
  WidgetFrameContext,
  WidgetSpaceContext,
  cn,
  focusRing,
  useHubSession,
  useIsPhone,
  useIsTouch,
  type HubSpace,
} from '@homehub/sdk'
import { Component, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import type { ComponentType, DragEvent, ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { HomeWidget } from '../registry'
import { Board } from './Board'
import { applyShownOrder, moveItem, refKey, useSaveHomeLayout, type Layout, type WidgetRef } from './layout'
import WidgetPicker from './WidgetPicker'

/** One broken widget must not take the whole Home page down. */
class WidgetBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  componentDidCatch(error: unknown) {
    console.error('[hub] widget crashed', error)
  }
  render() {
    if (this.state.failed) {
      return <ErrorState title="This widget could not be shown." body="Reload the page to try again." />
    }
    return this.props.children
  }
}

/** One cell on Home: the widget, its saved entry, and the shared space it is pinned to (or null). */
type Entry = { widget: HomeWidget; ref: WidgetRef; key: string; space: HubSpace | null; label: string }

/** Where a dragged widget would land, seen from the cell under the pointer. */
type Drop = 'before' | 'after'

/** The widget's own content. While Home is being edited it is shown but cannot be used. */
function WidgetBody({ entry, editing }: { entry: Entry; editing: boolean }) {
  const { widget } = entry
  const ref = useRef<HTMLDivElement>(null)
  // `inert` as a DOM property: links and buttons inside the widget leave the tab order while editing.
  useEffect(() => {
    if (ref.current) ref.current.inert = editing
  }, [editing])
  return (
    // `data-widget-body` marks where core's frame ends and the module's own drawing starts.
    <div ref={ref} data-widget-body="" className={cn('flex min-w-0 flex-1 flex-col', editing && 'pointer-events-none select-none opacity-60')}>
      {/* The widget passes this on as `space` to its requests (useWidgetSpace). */}
      <WidgetSpaceContext.Provider value={entry.ref.space_id ?? 'private'}>
        <WidgetBoundary>
          <Suspense
            fallback={
              // The head is already drawn from the panel entry; only the body waits for the widget's code.
              <div role="status" aria-label={`Loading ${entry.label}`}>
                <SkeletonRows count={3} />
              </div>
            }
          >
            <widget.component />
          </Suspense>
        </WidgetBoundary>
      </WidgetSpaceContext.Provider>
    </div>
  )
}

type CellProps = {
  entry: Entry
  /** The board's span classes for this cell. */
  span: string
  index: number
  count: number
  editing: boolean
  dragging: boolean
  drop: Drop | null
  onMove: (to: number, focus: 'up' | 'down') => void
  onRemove: () => void
  onDragStart: (event: DragEvent<HTMLLIElement>) => void
  onDragOver: (event: DragEvent<HTMLLIElement>) => void
  onDragLeave: (event: DragEvent<HTMLLIElement>) => void
  onDrop: (event: DragEvent<HTMLLIElement>) => void
  onDragEnd: () => void
}

/**
 * One cell of the board. Core draws its head from the panel entry (icon, title as a link to the
 * module, the shared space), so the head is there before the widget's code has loaded. A kit
 * `Widget` hands its count and aside to the head through `WidgetFrameContext`; an older panel just
 * renders its content in the body.
 */
function WidgetCell({ entry, span, index, count, editing, dragging, drop, onMove, onRemove, ...drag }: CellProps) {
  const { widget, space, label } = entry
  const phone = useIsPhone()
  const touch = useIsTouch()
  const headingId = `widget-${widget.featureId}-${widget.id}${space ? `-s${space.id}` : ''}`
  const spaceId = `${headingId}-space`
  // The element the widget's count and aside are portalled into; state, so the widget hears when it exists.
  const [slot, setSlot] = useState<HTMLElement | null>(null)
  const frame = useMemo(() => ({ headSlot: slot }), [slot])
  const icon = widget.icon ? <Icon name={widget.icon} className="text-fg-3" /> : null
  // In edit mode the grip takes the icon's place where dragging works (a mouse); on touch the arrows do it.
  const lead = editing && !touch ? <Icon name="grip-vertical" className="text-fg-3" /> : icon
  const title = <span className="truncate underline-offset-3 group-hover:underline">{widget.title}</span>

  return (
    <li
      data-testid="home-widget"
      data-widget-id={entry.key}
      data-space-id={space?.id}
      data-dragging={dragging || undefined}
      data-drop={drop ?? undefined}
      className={cn(
        'relative flex min-w-0 bg-surface',
        span,
        editing && !touch && 'cursor-grab',
        dragging && 'z-10 shadow-elev-1',
        // The target gets a 2px ring and a bar on the side the widget will land: a shape, not only a colour.
        drop && 'z-10 outline-2 -outline-offset-2 outline-accent',
      )}
      draggable={editing}
      {...(editing ? drag : {})}
    >
      <section
        aria-labelledby={space ? `${headingId} ${spaceId}` : headingId}
        className="flex min-w-0 flex-1 flex-col p-(--card-pad)"
      >
        <div className="mb-3.5 flex min-h-6 items-center gap-2">
          <h2 id={headingId} className="flex min-w-0 text-body font-semibold text-fg">
            {widget.href && !editing ? (
              // 24px high with a mouse, and a 44px hit area on touch (WCAG 2.5.8), without moving the head.
              <Link
                to={widget.href}
                data-hit-area=""
                className={cn(
                  "group relative flex min-h-6 min-w-0 items-center gap-2 rounded-sm touch:after:absolute touch:after:inset-x-0 touch:after:-inset-y-2.5 touch:after:content-['']",
                  focusRing,
                )}
              >
                {lead}
                {title}
              </Link>
            ) : (
              <span className="flex min-w-0 items-center gap-2">
                {lead}
                {title}
              </span>
            )}
          </h2>
          {space ? (
            <span id={spaceId} data-testid="widget-space" className="min-w-0 shrink-3 truncate text-meta text-fg-3">
              Shared: {space.name}
            </span>
          ) : null}
          {/* Hidden while editing, so the arrows have the room; the widget keeps rendering into it. */}
          <span ref={setSlot} data-widget-head="" className={cn('flex min-w-0 flex-1 items-center gap-2', editing && 'hidden')} />
          {editing ? (
            // Negative margins keep the head 24px high, so nothing moves when edit mode starts.
            <div className="-my-1.5 -mr-2 ml-auto flex shrink-0 items-center gap-1 touch:-my-2.5">
              {/* One column on a phone (up and down); a grid from md up (earlier and later). */}
              <IconButton
                icon={phone ? 'chevron-up' : 'chevron-left'}
                label={`Move ${label} up`}
                data-action="up"
                disabled={index === 0}
                onClick={() => onMove(index - 1, 'up')}
              />
              <IconButton
                icon={phone ? 'chevron-down' : 'chevron-right'}
                label={`Move ${label} down`}
                data-action="down"
                disabled={index === count - 1}
                onClick={() => onMove(index + 1, 'down')}
              />
              <IconButton icon="x" label={`Remove ${label}`} data-action="remove" onClick={onRemove} />
            </div>
          ) : null}
        </div>
        <WidgetFrameContext.Provider value={frame}>
          <WidgetBody entry={entry} editing={editing} />
        </WidgetFrameContext.Provider>
      </section>
      {drop ? (
        <span
          aria-hidden="true"
          className={cn(
            'pointer-events-none absolute bg-accent',
            phone ? 'inset-x-0 h-1' : 'inset-y-0 w-1',
            drop === 'before' ? (phone ? 'top-0' : 'left-0') : phone ? 'bottom-0' : 'right-0',
          )}
        />
      ) : null}
    </li>
  )
}

/** What the board needs from the page around it: a header with these actions, and the content under it. */
export type HomeFrameProps = {
  /** The board's buttons: Edit, or Add widget and Done while editing. */
  actions?: ReactNode
  /** Replaces the date line while editing, with how to reorder. */
  subtitle?: ReactNode
  children?: ReactNode
}

/**
 * Home's widget area: the user's widgets in their saved order, or the empty state with the one
 * "Add widget" action. Edit mode adds remove and reorder (drag, or the arrow buttons). Every change
 * shows at once and is saved in the background. It renders the page (`Frame`), so its buttons sit in
 * the page header.
 */
export default function WidgetBoard({
  available,
  layout,
  Frame,
}: {
  available: HomeWidget[]
  layout: Layout
  Frame: ComponentType<HomeFrameProps>
}) {
  const save = useSaveHomeLayout()
  const [editing, setEditing] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)
  const [announcement, setAnnouncement] = useState('')
  const [dragKey, setDragKey] = useState<string | null>(null)
  const [overKey, setOverKey] = useState<string | null>(null)
  const boardRef = useRef<HTMLDivElement>(null)
  /** Where keyboard focus should land once the next layout or mode change is on screen. */
  const focusAfterChange = useRef<string | null>(null)

  const session = useHubSession()
  const byKey = useMemo(() => new Map(available.map((w) => [w.key, w])), [available])
  const spaces = useMemo(
    () => new Map((session?.spaces ?? []).filter((sp) => sp.kind === 'shared').map((sp) => [sp.id, sp])),
    [session],
  )
  const spaceGone = (ref: WidgetRef) => ref.space_id != null && !spaces.has(ref.space_id)
  const refs = layout.widgets
  const keys = refs.map(refKey)
  // Ids this build does not know (their feature is not installed) are skipped, not shown as errors.
  // An entry whose shared space is gone (left, deleted) is skipped too.
  const shown: Entry[] = refs.flatMap((ref) => {
    const widget = byKey.get(ref.id)
    if (!widget || spaceGone(ref)) return []
    const space = ref.space_id == null ? null : spaces.get(ref.space_id)!
    return [{ widget, ref, key: refKey(ref), space, label: space ? `${widget.title} (${space.name})` : widget.title }]
  })
  const shownKeys = shown.map((e) => e.key)
  const order = shownKeys.join('|')
  // Edit mode ends with the last widget, so a first add from the empty state does not open it again.
  // Set here, not in `remove`: the layout empties a moment after the click, and focus waits for that.
  if (editing && shown.length === 0) setEditing(false)
  const isEditing = editing && shown.length > 0
  const dragIndex = dragKey ? shownKeys.indexOf(dragKey) : -1

  // After a move, a remove or a switch of mode the pressed button may have moved or gone: put focus back.
  useEffect(() => {
    const selector = focusAfterChange.current
    focusAfterChange.current = null
    if (!selector) return
    const candidates = boardRef.current?.querySelectorAll<HTMLButtonElement>(selector) ?? []
    for (const el of candidates) {
      if (!el.disabled) {
        el.focus()
        return
      }
    }
  }, [order, isEditing])

  /** Saves entries by key. Entries for a gone space are dropped: the server would refuse them. */
  const commit = (nextKeys: string[], added?: WidgetRef) => {
    const byRef = new Map(refs.map((ref) => [refKey(ref), ref]))
    if (added) byRef.set(refKey(added), added)
    const next = nextKeys.flatMap((key) => byRef.get(key) ?? []).filter((ref) => !spaceGone(ref))
    save.mutate({ widgets: next })
  }

  const spaceLabel = (widget: HomeWidget, spaceId?: number) => {
    const space = spaceId == null ? undefined : spaces.get(spaceId)
    return space ? `${widget.title} (${space.name})` : widget.title
  }

  const add = (widget: HomeWidget, spaceId?: number) => {
    const ref: WidgetRef = spaceId == null ? { id: widget.key } : { id: widget.key, space_id: spaceId }
    const key = refKey(ref)
    if (keys.includes(key)) return
    commit([...keys, key], ref)
    setAnnouncement(`${spaceLabel(widget, spaceId)} added to Home.`)
  }

  const removeEntry = (key: string) => {
    const entry = shown.find((e) => e.key === key)
    if (!entry) return
    const at = shownKeys.indexOf(key)
    const neighbour = shownKeys[at + 1] ?? shownKeys[at - 1]
    if (!pickerOpen) {
      focusAfterChange.current = neighbour
        ? `[data-widget-id="${neighbour}"] [data-action="remove"]`
        : '[data-action="add"]'
    }
    commit(keys.filter((k) => k !== key))
    setAnnouncement(`${entry.label} removed from Home.`)
  }
  const remove = (widget: HomeWidget, spaceId?: number) =>
    removeEntry(refKey(spaceId == null ? { id: widget.key } : { id: widget.key, space_id: spaceId }))

  const move = (from: number, to: number, focus?: 'up' | 'down') => {
    const widget = shown[from]
    if (!widget || from === to || to < 0 || to >= shown.length) return
    if (focus) {
      const other = focus === 'up' ? 'down' : 'up'
      focusAfterChange.current = [focus, other]
        .map((action) => `[data-widget-id="${widget.key}"] [data-action="${action}"]`)
        .join(', ')
    }
    commit(applyShownOrder(keys, moveItem(shownKeys, from, to)))
    setAnnouncement(`${widget.label} moved to position ${to + 1} of ${shown.length}.`)
  }

  /** Edit and Done replace each other in the header, so focus follows to the one now there. */
  const switchMode = (next: boolean) => {
    focusAfterChange.current = next ? '[data-action="done"]' : '[data-action="edit"]'
    setEditing(next)
  }

  const endDrag = () => {
    setDragKey(null)
    setOverKey(null)
  }

  const actions =
    shown.length === 0 ? null : isEditing ? (
      <>
        <Button variant="secondary" icon="plus" data-action="add" onClick={() => setPickerOpen(true)}>
          Add widget
        </Button>
        <Button variant="primary" data-action="done" onClick={() => switchMode(false)}>
          Done
        </Button>
      </>
    ) : (
      <Button variant="ghost" icon="pencil" data-action="edit" aria-label="Edit Home" onClick={() => switchMode(true)}>
        Edit
      </Button>
    )

  const hint = (
    <>
      <span className="touch:hidden">Drag a widget to reorder, or use its arrows.</span>
      <span className="hidden touch:inline">Use the arrows to reorder.</span>
    </>
  )

  const emptyState = (
    <Sheet>
      <SheetSection title="Your Home is empty" width="narrow">
        <p className="text-body text-fg-2">
          {available.length > 0
            ? 'Home keeps the things you check every day in one place, picked from the modules you use.'
            : 'There are no widgets yet. Each tool you add to Home Hub brings its own.'}
        </p>
        {available.length > 0 ? (
          <div className="mt-4">
            <Button variant="primary" icon="plus" data-action="add" onClick={() => setPickerOpen(true)}>
              Add widget
            </Button>
          </div>
        ) : null}
      </SheetSection>
    </Sheet>
  )

  const board = (
    <Board
      cells={shown.map((entry, index) => ({
        key: entry.key,
        size: entry.widget.size,
        render: (span) => (
          <WidgetCell
            entry={entry}
            span={span}
            index={index}
            count={shown.length}
            editing={isEditing}
            dragging={dragKey === entry.key}
            drop={overKey === entry.key && dragKey !== entry.key ? (dragIndex < index ? 'after' : 'before') : null}
            onMove={(to, focus) => move(index, to, focus)}
            onRemove={() => removeEntry(entry.key)}
            onDragStart={(event) => {
              event.dataTransfer.effectAllowed = 'move'
              event.dataTransfer.setData('text/plain', entry.label)
              setDragKey(entry.key)
            }}
            onDragOver={(event) => {
              if (!dragKey || dragKey === entry.key) return
              event.preventDefault() // allows the drop
              event.dataTransfer.dropEffect = 'move'
              if (overKey !== entry.key) setOverKey(entry.key)
            }}
            onDragLeave={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                setOverKey((current) => (current === entry.key ? null : current))
              }
            }}
            onDrop={(event) => {
              event.preventDefault()
              if (dragKey) move(shownKeys.indexOf(dragKey), index)
              endDrag()
            }}
            onDragEnd={endDrag}
          />
        ),
      }))}
    />
  )

  return (
    <div ref={boardRef}>
      {/* One tree for both states, so the open picker survives the first add and the last remove. */}
      <Frame actions={actions} subtitle={isEditing ? hint : undefined}>
        <p role="status" aria-live="polite" className="sr-only">
          {announcement}
        </p>
        {save.isError ? <Notice tone="out">That change could not be saved, so it was undone. Try it again.</Notice> : null}
        {shown.length === 0 ? emptyState : board}
      </Frame>
      <WidgetPicker
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        available={available}
        added={new Set(shownKeys)}
        onAdd={add}
        onRemove={remove}
        // The button that opened the picker may be gone (the empty state after a first add), so
        // focus goes to whichever of "Add widget" and "Edit" is on screen now.
        onCloseAutoFocus={(event) => {
          const target = boardRef.current?.querySelector<HTMLElement>('[data-action="add"], [data-action="edit"]')
          if (!target) return
          event.preventDefault()
          target.focus()
        }}
      />
    </div>
  )
}
