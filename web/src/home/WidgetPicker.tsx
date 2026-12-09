import {
  Badge,
  Button,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Icon,
  Row,
  Rows,
  useHubSession,
  type HubSpace,
} from '@homehub/sdk'
import { useState } from 'react'
import type { HomeWidget } from '../registry'
import { refKey } from './layout'

type Group = { featureId: string; featureName: string; widgets: HomeWidget[] }

function groupByFeature(widgets: HomeWidget[]): Group[] {
  const groups = new Map<string, Group>()
  for (const widget of widgets) {
    const group = groups.get(widget.featureId) ?? {
      featureId: widget.featureId,
      featureName: widget.featureName,
      widgets: [],
    }
    group.widgets.push(widget)
    groups.set(widget.featureId, group)
  }
  return [...groups.values()]
}

/** The widget's icon in a fixed 20px slot, so rows line up when a panel has none. */
function WidgetIcon({ widget }: { widget: HomeWidget }) {
  return <span className="flex size-5">{widget.icon ? <Icon name={widget.icon} /> : null}</span>
}

/** A name with the quiet "Added" badge beside it. */
function Name({ children, added }: { children: string; added: boolean }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      {children}
      {added ? <Badge>Added</Badge> : null}
    </span>
  )
}

/** Mounted once per step: focus moves to its first button, so the keyboard is never left on nothing. */
const focusFirstButton = (list: HTMLElement | null) => list?.querySelector<HTMLButtonElement>('button')?.focus()
const focusOnMount = (button: HTMLElement | null) => button?.focus()

/** The extra step for a widget of a shared module: which space the cell shows. */
function SpaceStep({
  widget,
  shared,
  added,
  onAdd,
  onRemove,
  onBack,
}: {
  widget: HomeWidget
  shared: HubSpace[]
  added: ReadonlySet<string>
  onAdd: (widget: HomeWidget, spaceId?: number) => void
  onRemove: (widget: HomeWidget, spaceId?: number) => void
  onBack: () => void
}) {
  const choices = [{ id: undefined as number | undefined, name: 'Private' }, ...shared.map((sp) => ({ id: sp.id, name: sp.name }))]
  return (
    <div data-testid="picker-space-step">
      <div className="flex items-center gap-3 text-fg-3">
        <WidgetIcon widget={widget} />
        <div className="min-w-0">
          <h3 className="text-body font-semibold text-fg">{widget.title}</h3>
          <p className="text-meta text-fg-2">Which space should it show?</p>
        </div>
      </div>
      <Rows ref={focusFirstButton} aria-label={`Spaces for ${widget.title}`} className="mt-3 border-t border-line">
        {choices.map((choice) => {
          const isAdded = added.has(refKey(choice.id == null ? { id: widget.key } : { id: widget.key, space_id: choice.id }))
          return (
            <Row
              key={choice.id ?? 'private'}
              title={<Name added={isAdded}>{choice.name}</Name>}
              action={
                isAdded ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    aria-label={`Remove ${widget.title} (${choice.name})`}
                    onClick={() => onRemove(widget, choice.id)}
                  >
                    Remove
                  </Button>
                ) : (
                  <Button
                    variant="secondary"
                    size="sm"
                    icon="plus"
                    aria-label={`Add ${widget.title} (${choice.name})`}
                    onClick={() => onAdd(widget, choice.id)}
                  >
                    Add
                  </Button>
                )
              }
            />
          )
        })}
      </Rows>
      <DialogActions
        back={
          <Button variant="ghost" icon="arrow-left" onClick={onBack}>
            All widgets
          </Button>
        }
      >
        <DialogClose asChild>
          <Button variant="primary">Done</Button>
        </DialogClose>
      </DialogActions>
    </div>
  )
}

/**
 * The "Add widget" dialog: every widget the installed features offer, grouped by feature. It shows
 * names, descriptions and icons only and never mounts a widget, so opening it loads no feature data.
 * It stays open after an add, so several widgets can be added in one go.
 */
export default function WidgetPicker({
  open,
  onOpenChange,
  available,
  added,
  onAdd,
  onRemove,
  onCloseAutoFocus,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  available: HomeWidget[]
  /** Entries already on Home (`refKey`: the widget key, plus the space for a pinned one). */
  added: ReadonlySet<string>
  onAdd: (widget: HomeWidget, spaceId?: number) => void
  onRemove: (widget: HomeWidget, spaceId?: number) => void
  /** Called when the dialog has closed and focus is about to return to the page. */
  onCloseAutoFocus?: (event: Event) => void
}) {
  const groups = groupByFeature(available)
  const session = useHubSession()
  const shared = session?.spaces.filter((sp) => sp.kind === 'shared') ?? []
  const [choosing, setChoosing] = useState<HomeWidget | null>(null)
  // Back from the space step, focus returns to the button that opened it.
  const [cameFrom, setCameFrom] = useState<string | null>(null)
  // A widget of a module with shared spaces asks "Private or which space" (the server's word wins).
  const hasSpaces = (widget: HomeWidget) =>
    shared.length > 0 &&
    (session?.modules.find((m) => m.name === widget.featureId)?.spaces ?? widget.featureSpaces) === 'shared'
  const anyAdded = (widget: HomeWidget) =>
    added.has(widget.key) || shared.some((sp) => added.has(refKey({ id: widget.key, space_id: sp.id })))
  const done = (
    <DialogClose asChild>
      <Button variant="primary">Done</Button>
    </DialogClose>
  )
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          setChoosing(null)
          setCameFrom(null)
        }
        onOpenChange(next)
      }}
    >
      <DialogContent
        title="Add widget"
        description="Pick what you want to see on Home. You can change it any time."
        size="lg"
        phone="sheet"
        onCloseAutoFocus={onCloseAutoFocus}
      >
        {choosing ? (
          <SpaceStep
            widget={choosing}
            shared={shared}
            added={added}
            onAdd={onAdd}
            onRemove={onRemove}
            onBack={() => {
              setCameFrom(choosing.key)
              setChoosing(null)
            }}
          />
        ) : groups.length === 0 ? (
          <>
            <p className="text-body text-fg-2">There are no widgets yet. Each tool you add to Home Hub brings its own.</p>
            <DialogActions>{done}</DialogActions>
          </>
        ) : (
          <>
            {/* The list scrolls on its own, so Done stays in view however many modules there are. */}
            <div className="-mx-(--card-pad) max-h-[min(60dvh,34rem)] overflow-y-auto border-y border-line px-(--card-pad)">
              {groups.map((group) => (
                <section key={group.featureId} aria-labelledby={`picker-group-${group.featureId}`} className="pt-4 pb-1">
                  <h3 id={`picker-group-${group.featureId}`} className="text-body font-semibold text-fg">
                    {group.featureName}
                  </h3>
                  <Rows>
                    {group.widgets.map((widget) => {
                      const spaced = hasSpaces(widget)
                      const isAdded = spaced ? anyAdded(widget) : added.has(widget.key)
                      return (
                        <Row
                          key={widget.key}
                          data-testid="picker-widget"
                          data-widget-id={widget.key}
                          leading={<WidgetIcon widget={widget} />}
                          title={<Name added={isAdded}>{widget.title}</Name>}
                          description={widget.description}
                          action={
                            spaced ? (
                              <Button
                                ref={cameFrom === widget.key ? focusOnMount : undefined}
                                variant="secondary"
                                size="sm"
                                // It opens the next step and never adds by itself, so it does not say "Add" beside "Added".
                                aria-label={`Add ${widget.title}: choose a space`}
                                onClick={() => setChoosing(widget)}
                              >
                                Choose a space
                              </Button>
                            ) : isAdded ? (
                              <Button
                                variant="secondary"
                                size="sm"
                                aria-label={`Remove ${widget.title}`}
                                onClick={() => onRemove(widget)}
                              >
                                Remove
                              </Button>
                            ) : (
                              <Button
                                variant="secondary"
                                size="sm"
                                icon="plus"
                                aria-label={`Add ${widget.title}`}
                                onClick={() => onAdd(widget)}
                              >
                                Add
                              </Button>
                            )
                          }
                        />
                      )
                    })}
                  </Rows>
                </section>
              ))}
            </div>
            <DialogActions>{done}</DialogActions>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
