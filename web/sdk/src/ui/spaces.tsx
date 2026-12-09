import { useRef } from 'react'
import type { KeyboardEvent } from 'react'
import { useHubSession } from '../session'
import { useModuleSpace } from '../spaces'
import { focusRing } from './actions'
import { cn } from './cn'
import { Select } from './forms'

/** "Ana", "Ana and Ben", "Ana, Ben and Cleo". */
export function joinNames(names: string[]): string {
  if (names.length <= 1) return names[0] ?? ''
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

/** True when the module keeps data in shared spaces and this person has joined at least one. */
function useSwitchable(moduleId: string) {
  const session = useHubSession()
  const space = useModuleSpace(moduleId)
  const shared = session?.modules.find((m) => m.name === moduleId)?.spaces === 'shared'
  return { ...space, visible: shared && space.shared.length > 0 }
}

// The look of `Segmented`: a `surface-2` track, the chosen one a `surface` box with a border.
const track = 'inline-flex max-w-full items-center gap-0.5 rounded-lg border border-line bg-surface-2 p-0.5'
const segment = cn(
  'inline-flex h-[calc(var(--control-h)-6px)] min-w-11 cursor-pointer items-center justify-center rounded-md border border-transparent px-3 text-meta font-medium whitespace-nowrap',
  'transition-colors',
  focusRing,
)
const segmentState = (checked: boolean) => (checked ? 'border-line-strong bg-surface text-fg' : 'text-fg-2 hover:text-fg')

/**
 * The module header's space control: "Private" plus one segment per shared space (with more than
 * three shared spaces: "Private" and a list). Renders nothing when the module has no shared spaces
 * or the person has joined none. Switching drops every cached module answer (the shell does that).
 */
export function SpaceSwitcher({ moduleId, className }: { moduleId: string; className?: string }) {
  const { active, shared, setActive, visible } = useSwitchable(moduleId)
  const group = useRef<HTMLDivElement>(null)
  if (!visible) return null

  const options: { id: number | null; label: string }[] = [
    { id: null, label: 'Private' },
    ...shared.map((s) => ({ id: s.id, label: s.name })),
  ]
  const activeId = active?.id ?? null
  const container = cn(track, className)

  if (shared.length > 3) {
    return (
      <div role="radiogroup" aria-label="Space" data-testid="hub-space-switcher" className={container}>
        <button
          type="button"
          role="radio"
          aria-checked={activeId === null}
          className={cn(segment, segmentState(activeId === null))}
          onClick={() => setActive(null)}
        >
          Private
        </button>
        <Select
          aria-label="Shared space"
          placeholder="Shared"
          value={activeId === null ? undefined : String(activeId)}
          onValueChange={(value) => setActive(Number(value))}
          options={shared.map((s) => ({ value: String(s.id), label: s.name }))}
          className={cn('h-[calc(var(--control-h)-6px)] w-auto min-w-36 rounded-md text-meta touch:text-meta', activeId === null ? 'border-transparent bg-transparent' : 'text-fg')}
        />
      </div>
    )
  }

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key]
    let next: number | undefined
    if (step !== undefined) next = (index + step + options.length) % options.length
    else if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = options.length - 1
    if (next === undefined) return
    event.preventDefault()
    setActive(options[next]!.id)
    group.current?.querySelectorAll<HTMLButtonElement>('[role="radio"]')[next]?.focus()
  }

  return (
    <div ref={group} role="radiogroup" aria-label="Space" data-testid="hub-space-switcher" className={container}>
      {options.map((option, index) => {
        const checked = option.id === activeId
        return (
          <button
            key={option.id ?? 'private'}
            type="button"
            role="radio"
            aria-checked={checked}
            tabIndex={checked ? 0 : -1}
            className={cn(segment, 'max-w-40 truncate', segmentState(checked))}
            onClick={() => setActive(option.id)}
            onKeyDown={(event) => onKeyDown(event, index)}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}

/**
 * One quiet line under a module's title in a shared space: "Shared with Ana and Ben" (the other
 * members who have joined), and for a viewer "You can look, not change". Nothing in the private space.
 */
export function SharedWith({ moduleId, className }: { moduleId: string; className?: string }) {
  const session = useHubSession()
  const { active, visible } = useSwitchable(moduleId)
  if (!visible || !active) return null
  const others = active.members
    .filter((m) => m.status === 'active' && m.user_id !== session?.userId)
    .map((m) => m.display_name)
  return (
    <p className={cn('text-meta text-fg-2', className)} data-testid="hub-shared-with">
      {others.length > 0 ? `Shared with ${joinNames(others)}` : 'Nobody else has joined yet'}
      {!active.can_write && <>. You can look, not change</>}
    </p>
  )
}
