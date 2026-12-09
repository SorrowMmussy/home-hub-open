import * as SelectPrimitive from '@radix-ui/react-select'
import * as React from 'react'
import { usePresentMode } from '../present'
import { focusRing, focusRingInset } from './actions'
import { cn } from './cn'
import { useCalm } from './context'
import { Field, fieldProps, inputBox, useField, type FieldTexts } from './field'
import { Icon } from './icons'
import { Mask } from './spoiler'

/*
 * Forms. A control's name is its label: `Field label` names the `Input`, `Textarea` or
 * `Select` inside it; the self-labelled fields take `label` themselves. Every control puts `id`, `data-*`
 * and `aria-*` on the control itself, the element that labels and tests look for.
 */

export { Field, Label, type FieldProps, type FieldTexts } from './field'

/** A 44px hit area around a control that keeps its drawing on touch. Goes with `data-hit-area`. */
const hitArea = "touch:after:absolute touch:after:inset-x-0 touch:after:-inset-y-1.5 touch:after:content-['']"

/* ---------- Input, Textarea ---------- */

export type InputProps = React.InputHTMLAttributes<HTMLInputElement> & {
  /**
   * An amount: in Present mode the box shows a mask until it has focus, and the value is not in the page
   * meanwhile. Pass a controlled `value`: a `defaultValue` lives in the DOM and cannot be taken out.
   */
  private?: boolean
}

/** A one-line text box. Inside a `Field` it takes the field's name, hint and error by itself. */
export const Input = React.forwardRef<HTMLInputElement, InputProps>(function Input(
  { className, type = 'text', private: isPrivate, onFocus, onBlur, ...props },
  ref,
) {
  const field = useField()
  const calm = useCalm()
  const present = usePresentMode()
  const [focused, setFocused] = React.useState(false)
  // An empty box has nothing to hide, so it shows no mask (a `defaultValue` cannot be told from here).
  const masked = Boolean(isPrivate) && present.on && !focused && props.value !== ''
  const input = (
    <input
      ref={ref}
      type={type}
      data-masked={masked ? '' : undefined}
      className={cn(inputBox(calm), masked && 'text-transparent caret-transparent selection:text-transparent', className)}
      {...props}
      // While masked the box holds nothing, so the amount is not in the page (it comes back on focus).
      {...(masked && props.value !== undefined ? { value: '' } : null)}
      {...fieldProps(field, props)}
      onFocus={(e) => {
        setFocused(true)
        onFocus?.(e)
      }}
      onBlur={(e) => {
        setFocused(false)
        onBlur?.(e)
      }}
    />
  )
  if (!isPrivate) return input
  return (
    <span className="relative block">
      {input}
      {masked ? (
        <span aria-hidden="true" className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-body text-fg-3 touch:text-field">
          <Mask />
        </span>
      ) : null}
    </span>
  )
})

/** A text box of several lines. It grows by hand (the corner), never by itself. */
export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(function Textarea(
  { className, rows = 3, ...props },
  ref,
) {
  const field = useField()
  const calm = useCalm()
  return <textarea ref={ref} rows={rows} className={cn(inputBox(calm), 'h-auto min-h-20 resize-y py-2', className)} {...props} {...fieldProps(field, props)} />
})

/* ---------- Select ---------- */

export type SelectOption = { value: string; label: string; disabled?: boolean }

export type SelectProps = {
  options: SelectOption[]
  value?: string
  onValueChange?: (value: string) => void
  placeholder?: string
  id?: string
  name?: string
  'aria-label'?: string
  'aria-describedby'?: string
  'aria-invalid'?: React.AriaAttributes['aria-invalid']
  disabled?: boolean
  className?: string
} & { [key: `data-${string}`]: string | undefined }

/** One of a list, in the same box as an `Input`, with a chevron. The Radix select. */
export function Select({ options, value, onValueChange, placeholder, name, disabled, className, 'aria-label': ariaLabel, ...props }: SelectProps) {
  const field = useField()
  const calm = useCalm()
  return (
    <SelectPrimitive.Root value={value} onValueChange={onValueChange} disabled={disabled} name={name}>
      <SelectPrimitive.Trigger
        aria-label={ariaLabel}
        className={cn(
          inputBox(calm),
          'inline-flex cursor-pointer items-center justify-between gap-2 text-left data-placeholder:text-fg-3',
          className,
        )}
        {...props}
        {...fieldProps(field, props)}
      >
        <span className="min-w-0 truncate">
          <SelectPrimitive.Value placeholder={placeholder} />
        </span>
        <SelectPrimitive.Icon className="shrink-0 text-fg-3">
          <Icon name="chevron-down" />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content
          position="popper"
          sideOffset={6}
          collisionPadding={8}
          className="z-50 max-h-(--radix-select-content-available-height) min-w-(--radix-select-trigger-width) animate-menu-in overflow-hidden rounded-xl bg-surface text-fg shadow-elev-2"
        >
          <SelectPrimitive.Viewport className="p-2">
            {options.map((option) => (
              <SelectPrimitive.Item
                key={option.value}
                value={option.value}
                disabled={option.disabled}
                className={cn(
                  'relative flex min-h-9 cursor-pointer items-center rounded-lg py-1.5 pr-8 pl-2.5 text-body select-none touch:min-h-11',
                  'data-highlighted:bg-hover data-disabled:cursor-default data-disabled:text-fg-3',
                  'data-[state=checked]:font-medium',
                  focusRingInset,
                )}
              >
                <SelectPrimitive.ItemText>{option.label}</SelectPrimitive.ItemText>
                <SelectPrimitive.ItemIndicator className="absolute right-2 text-accent">
                  <Icon name="tick" size={16} />
                </SelectPrimitive.ItemIndicator>
              </SelectPrimitive.Item>
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  )
}

/* ---------- Checkbox, Switch ---------- */

type ToggleTexts = {
  /** The words beside the box. They are part of the target. Leave out only where a row or a table names it. */
  label?: React.ReactNode
  /** One quiet line under the label. */
  description?: React.ReactNode
}

export type CheckboxProps = Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type'> &
  ToggleTexts & {
    /** Some, not all, of a group are ticked. */
    indeterminate?: boolean
  }

/**
 * The label element wraps the description too (both are the target), so the box is named by the label
 * words alone and described by the description, like a `Field`.
 */
function useToggleWiring({ label, description }: ToggleTexts) {
  const auto = React.useId()
  const ids = { label: `${auto}-label`, description: `${auto}-description` }
  const aria = label !== undefined && description ? { 'aria-labelledby': ids.label, 'aria-describedby': ids.description } : null
  return { ids, aria }
}

function withLabel(
  control: React.ReactElement,
  { label, description }: ToggleTexts,
  ids: { label: string; description: string },
  disabled: boolean | undefined,
  className?: string,
) {
  if (label === undefined) return control
  return (
    <label className={cn('flex min-h-6 cursor-pointer items-start gap-2.5 touch:min-h-11 touch:items-center', disabled && 'cursor-default opacity-50', className)}>
      {control}
      <span className="min-w-0">
        <span id={ids.label} className="block text-body text-fg">
          {label}
        </span>
        {description ? (
          <span id={ids.description} className="block text-meta text-fg-3">
            {description}
          </span>
        ) : null}
      </span>
    </label>
  )
}

/**
 * A choice that is saved with a form. A 20px box in a 24px hit area; ticked is an `accent` fill with a
 * check mark, so it is not marked by colour alone. A real `input type="checkbox"`.
 */
export const Checkbox = Object.assign(
  React.forwardRef<HTMLInputElement, CheckboxProps>(function Checkbox({ label, description, indeterminate, className, disabled, ...props }, ref) {
    const local = React.useRef<HTMLInputElement | null>(null)
    const wiring = useToggleWiring({ label, description })
    React.useEffect(() => {
      if (local.current) local.current.indeterminate = Boolean(indeterminate)
    }, [indeterminate])
    const control = (
      <span className={cn('relative inline-grid size-6 shrink-0 place-items-center', label === undefined && className)}>
        <input
          ref={(node) => {
            local.current = node
            if (typeof ref === 'function') ref(node)
            else if (ref) ref.current = node
          }}
          type="checkbox"
          disabled={disabled}
          className={cn(
            'peer size-5 cursor-pointer appearance-none rounded-sm border-[1.5px] border-line-strong bg-surface transition-colors',
            'checked:border-accent checked:bg-accent indeterminate:border-accent indeterminate:bg-accent',
            'hover:border-fg-3 checked:hover:border-accent-hover checked:hover:bg-accent-hover',
            'disabled:cursor-default disabled:opacity-50 disabled:hover:border-line-strong',
            focusRing,
          )}
          {...wiring.aria}
          {...props}
        />
        <span className="pointer-events-none absolute text-accent-fg opacity-0 peer-checked:opacity-100 peer-indeterminate:opacity-0">
          <Icon name="tick" size={16} />
        </span>
        <span className="pointer-events-none absolute text-accent-fg opacity-0 peer-indeterminate:opacity-100">
          <Icon name="minus" size={16} />
        </span>
      </span>
    )
    return withLabel(control, { label, description }, wiring.ids, disabled, className)
  }),
  // A `Row` whose `leading` is one of these makes the row that control's label.
  { hubRowControl: true },
)

export type SwitchProps = Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type' | 'role'> & ToggleTexts

/** A setting that applies at once. The thumb's side says on or off, so it is not colour alone. */
export const Switch = Object.assign(
  React.forwardRef<HTMLInputElement, SwitchProps>(function Switch({ label, description, className, disabled, ...props }, ref) {
    const wiring = useToggleWiring({ label, description })
    const control = (
      <span className={cn('relative inline-flex h-6 w-9 shrink-0 items-center', label === undefined && className)}>
        <input
          ref={ref}
          type="checkbox"
          role="switch"
          disabled={disabled}
          className={cn(
            'peer h-5 w-9 cursor-pointer appearance-none rounded-full border border-line-strong bg-surface transition-colors',
            'checked:border-accent checked:bg-accent hover:border-fg-3 checked:hover:border-accent-hover checked:hover:bg-accent-hover',
            'disabled:cursor-default disabled:opacity-50',
            focusRing,
          )}
          {...wiring.aria}
          {...props}
        />
        <span className="pointer-events-none absolute left-0.75 size-3.5 rounded-full bg-fg-3 transition-transform duration-(--dur-2) peer-checked:translate-x-4 peer-checked:bg-accent-fg" />
      </span>
    )
    return withLabel(control, { label, description }, wiring.ids, disabled, className)
  }),
  { hubRowControl: true },
)

/* ---------- RadioGroup ---------- */

export type RadioOption = { value: string; label: React.ReactNode; description?: React.ReactNode; disabled?: boolean }

export type RadioGroupProps = {
  /** Names the group. Inside a `Field` the field's label does, and this is not needed. */
  label?: string
  value: string | null | undefined
  onValueChange: (value: string) => void
  options: RadioOption[]
  /** The form name of the radios. Made up when left out. */
  name?: string
  disabled?: boolean
  className?: string
} & { id?: string; [key: `data-${string}`]: string | undefined } & React.AriaAttributes

/** One answer of a few, each with its own line. Real radio inputs: the arrow keys move and pick. */
export function RadioGroup({ label, value, onValueChange, options, name, disabled, className, ...props }: RadioGroupProps) {
  const field = useField()
  const auto = React.useId()
  return (
    <div
      role="radiogroup"
      aria-label={label}
      aria-labelledby={label ? undefined : field?.labelId}
      aria-describedby={field?.describedBy}
      aria-invalid={field?.invalid || undefined}
      id={field?.id}
      className={cn('flex flex-col gap-1', className)}
      {...props}
    >
      {options.map((option, i) => {
        const off = disabled || option.disabled
        // Named by its label words alone and described by its description, like a `Checkbox`.
        const ids = { label: `${auto}-${i}-label`, description: `${auto}-${i}-description` }
        return (
          <label key={option.value} className={cn('flex min-h-6 cursor-pointer items-start gap-2.5 touch:min-h-11 touch:items-center', off && 'cursor-default opacity-50')}>
            <span className="relative inline-grid size-6 shrink-0 place-items-center">
              <input
                type="radio"
                name={name ?? auto}
                value={option.value}
                checked={value === option.value}
                disabled={off}
                onChange={() => onValueChange(option.value)}
                aria-labelledby={option.description ? ids.label : undefined}
                aria-describedby={option.description ? ids.description : undefined}
                className={cn(
                  'peer size-5 cursor-pointer appearance-none rounded-full border-[1.5px] border-line-strong bg-surface transition-colors',
                  'checked:border-accent hover:border-fg-3 checked:hover:border-accent disabled:cursor-default',
                  focusRing,
                )}
              />
              <span className="pointer-events-none absolute size-2.5 rounded-full bg-accent opacity-0 peer-checked:opacity-100" />
            </span>
            <span className="min-w-0">
              <span id={ids.label} className="block text-body text-fg">
                {option.label}
              </span>
              {option.description ? (
                <span id={ids.description} className="block text-meta text-fg-3">
                  {option.description}
                </span>
              ) : null}
            </span>
          </label>
        )
      })}
    </div>
  )
}

/* ---------- SearchField ---------- */

export type SearchFieldProps = Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type' | 'value' | 'onChange'> &
  Partial<FieldTexts> & {
    /** The field's name. Not drawn unless `labelHidden={false}`: the search icon and the placeholder show its job. */
    label: string
    value: string
    onValueChange: (value: string) => void
  }

/** A search box: a search icon, the text, and a clear button while there is text. A `search` landmark. */
export const SearchField = React.forwardRef<HTMLInputElement, SearchFieldProps>(function SearchField(
  { label, hint, error, optional, labelHidden = true, value, onValueChange, className, id, ...props },
  ref,
) {
  const calm = useCalm()
  const local = React.useRef<HTMLInputElement | null>(null)
  return (
    <Field label={label} hint={hint} error={error} optional={optional} labelHidden={labelHidden} id={id} className={className}>
      <SearchBox
        ref={(node) => {
          local.current = node
          if (typeof ref === 'function') ref(node)
          else if (ref) ref.current = node
        }}
        calm={calm}
        value={value}
        onValueChange={onValueChange}
        onClear={() => {
          onValueChange('')
          local.current?.focus()
        }}
        {...props}
      />
    </Field>
  )
})

const SearchBox = React.forwardRef<
  HTMLInputElement,
  Omit<React.InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange'> & { calm: boolean; value: string; onValueChange: (value: string) => void; onClear: () => void }
>(function SearchBox({ calm, value, onValueChange, onClear, ...props }, ref) {
  const field = useField()
  return (
    <div role="search" className="relative">
      <span className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-fg-3">
        <Icon name="search" />
      </span>
      <input
        ref={ref}
        type="search"
        value={value}
        onChange={(e) => onValueChange(e.target.value)}
        className={cn(inputBox(calm), 'px-10 [&::-webkit-search-cancel-button]:appearance-none')}
        {...props}
        {...fieldProps(field, props)}
      />
      {value ? (
        <button
          type="button"
          aria-label="Clear search"
          data-hit-area=""
          onClick={onClear}
          className={cn(
            'absolute inset-y-0 right-1 my-auto inline-grid size-7 cursor-pointer place-items-center rounded-md text-fg-3 transition-colors hover:bg-hover hover:text-fg touch:size-9',
            // 36 drawn on touch, 44 to hit: the field around it is 44 high.
            "touch:after:absolute touch:after:-inset-1 touch:after:content-['']",
            focusRing,
          )}
        >
          <Icon name="x" size={16} />
        </button>
      ) : null}
    </div>
  )
})

/* ---------- Chip, ChipGroup ---------- */

type ChipGroupState = {
  type: 'multiple' | 'single'
  value: string | null | undefined
  pick: (value: string) => void
  disabled: boolean
  /** The value that holds the one tab stop of a single group. */
  tabStop: string | null | undefined
}

const ChipGroupContext = React.createContext<ChipGroupState | null>(null)

export type ChipProps = Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'value'> & {
  /** On or off, for a filter chip (`aria-pressed`). In a single group the group decides. */
  pressed?: boolean
  onPressedChange?: (pressed: boolean) => void
  /** This chip's answer in a `ChipGroup type="single"`. */
  value?: string
  /** A plain total after the label. A chip with a count of 0 is disabled. */
  count?: number
  /** The words for the count when the number needs them. */
  countLabel?: string
  /** A key of the icon registry, before the label. */
  icon?: string
  /** Why a disabled chip cannot be used: its tooltip and its description for screen readers. */
  reason?: string
  /** Makes the chip a label of a filter already applied, with one button that removes it. */
  onRemove?: () => void
}

const chipBase = cn(
  'relative inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full border border-line-strong bg-surface px-3 text-meta font-medium whitespace-nowrap text-fg-2 select-none touch:min-w-11',
  'transition-colors',
)

/** A 32px pill: a filter that is on or off, or one answer of a single-choice group. */
export const Chip = React.forwardRef<HTMLButtonElement, ChipProps>(function Chip(
  { pressed, onPressedChange, value, count, countLabel, icon, reason, onRemove, disabled, className, children, onClick, ...props },
  ref,
) {
  const group = React.useContext(ChipGroupContext)
  const descId = React.useId()
  const body = (
    <>
      {icon ? <Icon name={icon} size={16} /> : null}
      {children}
      {count !== undefined ? (
        <>
          {/* The space keeps the name "Blocked 3", not "Blocked3"; the flex row drops it from sight. */}{' '}
          {/* With words the count is an image named by them, like `Count`: a plain span may not carry a name. */}
          <span className="tabular-nums text-fg-3" {...(countLabel ? { role: 'img', 'aria-label': countLabel } : null)}>
            {count > 99 ? '99+' : count}
          </span>
        </>
      ) : null}
    </>
  )

  if (onRemove) {
    const text = typeof children === 'string' ? children : undefined
    return (
      <span data-chip="" className={cn(chipBase, 'pr-1', className)}>
        {body}
        <button
          ref={ref}
          type="button"
          aria-label={text ? `Remove filter: ${text}` : 'Remove filter'}
          data-hit-area=""
          onClick={onRemove}
          disabled={disabled}
          className={cn(
            'inline-grid size-6 cursor-pointer place-items-center rounded-full text-fg-3 transition-colors hover:bg-hover hover:text-fg',
            // On touch the whole chip is the hit area, and 6px past its end: the x sits 16px in from the end,
            // so a finger has 22px on its right as above and below it.
            "touch:after:absolute touch:after:left-0 touch:after:-right-1.5 touch:after:-inset-y-1.5 touch:after:content-['']",
            focusRing,
          )}
          {...props}
        >
          <Icon name="x" size={16} />
        </button>
      </span>
    )
  }

  const single = group?.type === 'single'
  const on = single ? group.value === value : Boolean(pressed)
  const off = disabled || group?.disabled || count === 0
  const why = reason ?? (count === 0 ? 'Nothing here right now' : undefined)
  return (
    <button
      ref={ref}
      type="button"
      data-chip=""
      data-hit-area=""
      role={single ? 'radio' : undefined}
      aria-checked={single ? on : undefined}
      aria-pressed={single ? undefined : on}
      aria-disabled={off || undefined}
      aria-describedby={off && why ? descId : undefined}
      title={off ? why : undefined}
      tabIndex={single ? (group.tabStop === value ? 0 : -1) : undefined}
      data-value={value}
      onClick={(e) => {
        if (off) return
        onClick?.(e)
        if (single && value !== undefined) group.pick(value)
        else onPressedChange?.(!on)
      }}
      className={cn(
        chipBase,
        hitArea,
        'cursor-pointer hover:bg-surface-2',
        // Selected: the soft fill and its ink, and no press darkening (ink on pressed soft falls under 4.5).
        on ? 'border-transparent bg-accent-soft text-accent-ink hover:bg-accent-soft' : 'active:bg-press',
        off && 'cursor-default opacity-50 hover:bg-surface',
        focusRing,
        className,
      )}
      {...props}
    >
      {on ? <Icon name="tick" size={16} /> : null}
      {body}
      {/* Hidden from the name; `aria-describedby` still reads it, so the reason is the description only. */}
      {off && why ? (
        <span id={descId} aria-hidden="true" className="sr-only">
          {why}
        </span>
      ) : null}
    </button>
  )
})

export type ChipGroupProps = {
  /** Names the group for screen readers. Not drawn. Inside a `Field` the field's label names it. */
  label?: string
  /** `multiple` (the default): each chip is its own on and off. `single`: a radiogroup, one chip chosen. */
  type?: 'multiple' | 'single'
  /** The chosen chip of a single group. */
  value?: string | null
  onValueChange?: (value: string | null) => void
  /** Single: a second tap on the chosen chip clears it, where "none" is a real answer. */
  clearable?: boolean
  disabled?: boolean
  className?: string
  children: React.ReactNode
} & { id?: string; [key: `data-${string}`]: string | undefined } & React.AriaAttributes

/** A row of chips that wraps. `type="single"` makes it a radiogroup where the arrow keys move. */
export function ChipGroup({ label, type = 'multiple', value, onValueChange, clearable, disabled, className, children, ...props }: ChipGroupProps) {
  const field = useField()
  const ref = React.useRef<HTMLDivElement | null>(null)
  const [first, setFirst] = React.useState<string | null>(null)
  // With nothing chosen the first chip holds the tab stop.
  React.useLayoutEffect(() => {
    if (type !== 'single') return
    const chip = ref.current?.querySelector<HTMLElement>('[role="radio"]:not([aria-disabled="true"])')
    setFirst(chip?.dataset.value ?? null)
  }, [type, children])

  const state: ChipGroupState = {
    type,
    value,
    disabled: Boolean(disabled),
    tabStop: value ?? first,
    pick: (next) => onValueChange?.(clearable && next === value ? null : next),
  }
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (type !== 'single') return
    const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0
    if (!step) return
    const chips = [...(ref.current?.querySelectorAll<HTMLElement>('[role="radio"]:not([aria-disabled="true"])') ?? [])]
    const at = chips.indexOf(document.activeElement as HTMLElement)
    if (at < 0 || chips.length === 0) return
    e.preventDefault()
    const next = chips[(at + step + chips.length) % chips.length]
    next?.focus()
    if (next?.dataset.value !== undefined) onValueChange?.(next.dataset.value)
  }
  return (
    <div
      ref={ref}
      role={type === 'single' ? 'radiogroup' : 'group'}
      aria-label={label}
      aria-labelledby={label ? undefined : field?.labelId}
      aria-describedby={field?.describedBy}
      aria-disabled={disabled || undefined}
      id={field?.id}
      onKeyDown={onKeyDown}
      className={cn('flex flex-wrap gap-2 touch:gap-y-3', className)}
      {...props}
    >
      <ChipGroupContext.Provider value={state}>{children}</ChipGroupContext.Provider>
    </div>
  )
}
