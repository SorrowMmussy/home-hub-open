import { Dialog, DialogContent, DialogTrigger, Icon, Tooltip, cn, focusRing, useIsPhone } from '@homehub/sdk'
import { useRef } from 'react'
import type { KeyboardEvent } from 'react'
import { useTheme } from '../theme'
import { GROUPS, SYSTEM_ID, SYSTEM_NAME, THEMES } from '../themes'
import { sheetRest, sheetRow, sideItem, sideRest } from './items'

type Option = { id: string; name: string }

/** Sections in display order. "Follow system" sits at the end of Default. */
const SECTIONS: { group: string; options: Option[] }[] = GROUPS.map((group) => ({
  group,
  options: [
    ...THEMES.filter((t) => t.group === group),
    ...(group === 'Default' ? [{ id: SYSTEM_ID, name: SYSTEM_NAME }] : []),
  ],
}))

const ALL: Option[] = SECTIONS.flatMap((s) => s.options)

/** One theme: its swatch, its name, and a tick when it is the chosen one. */
function Tile({
  option,
  selected,
  tabStop,
  onSelect,
}: {
  option: Option
  selected: boolean
  tabStop: boolean
  onSelect: () => void
}) {
  const isSystem = option.id === SYSTEM_ID
  return (
    <button
      type="button"
      data-swatch={option.id}
      aria-label={option.name}
      aria-pressed={selected}
      tabIndex={tabStop ? 0 : -1}
      onClick={onSelect}
      className={cn(
        'flex h-11 min-w-0 cursor-pointer items-center gap-2.5 rounded-lg border px-2.5 text-left transition-colors',
        selected
          ? 'border-accent bg-accent-soft font-medium text-accent-ink'
          : 'border-line text-fg hover:border-line-strong hover:bg-hover active:bg-press',
        focusRing,
      )}
    >
      {/* The swatch previews the theme itself (its background and its accent), so it reads that theme's tokens. */}
      <span
        aria-hidden="true"
        data-theme={isSystem ? undefined : option.id}
        className={cn('size-6 shrink-0 rounded-full border border-line-strong', isSystem ? 'theme-swatch-system' : 'theme-swatch')}
      />
      <span className="min-w-0 flex-1 truncate">{option.name}</span>
      {selected ? <Icon name="tick" size={16} /> : null}
    </button>
  )
}

function PickerBody() {
  const { theme, setTheme } = useTheme()
  const gridRef = useRef<HTMLDivElement>(null)
  const columns = useIsPhone() ? 2 : 3
  const activeId = ALL.some((o) => o.id === theme) ? theme : ALL[0]!.id

  // Arrow keys move focus only; Enter and Space choose the focused theme, as on any button.
  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const buttons = Array.from(gridRef.current?.querySelectorAll<HTMLButtonElement>('[data-swatch]') ?? [])
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
    if (index === -1) return
    const step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: columns, ArrowUp: -columns }[e.key]
    if (step === undefined) {
      if (e.key === 'Home') buttons[0]?.focus()
      else if (e.key === 'End') buttons[buttons.length - 1]?.focus()
      else return
      e.preventDefault()
      return
    }
    e.preventDefault()
    // Up and Down stay put at the edges; Left and Right flow across the sections.
    buttons[index + step]?.focus()
  }

  return (
    <div ref={gridRef} onKeyDown={onKeyDown} className="flex flex-col gap-5">
      {SECTIONS.map(({ group, options }) => {
        const headingId = `theme-section-${group.toLowerCase()}`
        return (
          <section key={group} role="group" aria-labelledby={headingId}>
            <h3 id={headingId} className="mb-2 text-meta font-medium text-fg-3">
              {group}
            </h3>
            <div className="grid grid-cols-2 gap-2 md:grid-cols-3">
              {options.map((option) => (
                <Tile
                  key={option.id}
                  option={option}
                  selected={option.id === theme}
                  tabStop={option.id === activeId}
                  onSelect={() => setTheme(option.id)}
                />
              ))}
            </div>
          </section>
        )
      })}
    </div>
  )
}

/**
 * The theme button and its dialog. `look` is where the button sits: `side` is a labelled entry of the
 * sidebar (the icon alone in the rail, with a tooltip), `sheet` a row of the phone's More sheet.
 */
export default function ThemePicker({ look = 'side', labels = true }: { look?: 'side' | 'sheet'; labels?: boolean }) {
  const { theme, resolved } = useTheme()
  const subtitle = theme === SYSTEM_ID ? `Follows the system (${resolved.name})` : resolved.name
  const trigger = (
    <DialogTrigger
      aria-label="Choose theme"
      className={look === 'sheet' ? cn(sheetRow, sheetRest) : cn(sideItem, sideRest, 'w-full')}
    >
      <span className="text-fg-3">
        <Icon name="palette" />
      </span>
      <span className={cn('min-w-0 flex-1 truncate text-left', look === 'side' && 'max-xl:sr-only')}>Theme</span>
    </DialogTrigger>
  )
  return (
    <Dialog>
      {look === 'side' && !labels ? (
        <Tooltip content="Theme" side="right">
          {trigger}
        </Tooltip>
      ) : (
        trigger
      )}
      <DialogContent title="Theme" description={subtitle} size="lg" phone="sheet">
        <PickerBody />
      </DialogContent>
    </Dialog>
  )
}
