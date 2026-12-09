import * as React from 'react'
import { usePresentMode } from '../present'
import { Button, IconButton, focusRing } from './actions'
import { cn } from './cn'
import { useCalm } from './context'
import { Badge } from './data'
import { Spinner } from './feedback'
import { Field, fieldProps, inputBox, useField, type FieldTexts } from './field'
import { formatDate, formatNumber } from './format'
import { Icon } from './icons'
import { Mask } from './spoiler'

/*
 * The self-labelled form fields: `NumberField`, `Scale`, `DateField`, `TimeField`,
 * `FileField`, and the answer buttons `OptionGroup` with `Option`. Each field takes `label`, `hint`,
 * `error`, `optional` and `labelHidden` itself and draws them with the kit's `Field`; its `id`,
 * `data-*` and `aria-*` land on the control, the element that labels and tests look for.
 */

/** Attributes a module passes so its tests can find a part. */
type Hooks = { [key: `data-${string}`]: string | undefined } & React.AriaAttributes & { id?: string }

/** Points a forwarded ref and the component's own ref at the same node. */
function assignRefs<T>(node: T | null, ...refs: Array<React.ForwardedRef<T> | React.MutableRefObject<T | null> | undefined>) {
  for (const target of refs) {
    if (typeof target === 'function') target(node)
    else if (target) target.current = node
  }
}

/** A key that a text field keeps for itself: number keys never pick an answer while someone types. */
function inField(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (Boolean(target.isContentEditable) || target.matches('input, textarea, select'))
}

/* ---------- NumberField ---------- */

const MINUS = '−'
const NUMBER = /^[-−]?(?:\d+(?:[.,]\d*)?|[.,]\d+)$/
/** Holding a step button: the first repeat after this long, then one step every `REPEAT_EVERY`. */
const REPEAT_AFTER = 400
const REPEAT_EVERY = 80

/** Digits after the point that `n` needs ("0.25" needs 2). */
function placesOf(n: number): number {
  if (!Number.isFinite(n) || Number.isInteger(n)) return 0
  const text = String(n)
  const exponent = /e-(\d+)$/.exec(text)
  return Math.min(10, exponent ? Number(exponent[1]) : (text.split('.')[1]?.length ?? 0))
}

/** The number a person typed: a comma counts as the decimal point; anything else that is not a number is null. */
function readNumber(text: string): number | null {
  const trimmed = text.trim()
  if (!NUMBER.test(trimmed)) return null
  const n = Number(trimmed.replace(MINUS, '-').replace(',', '.'))
  if (!Number.isFinite(n)) return null
  return n === 0 ? 0 : n
}

/** The text a number shows in the box: the step's decimals (75.8 and 76.0 for 0.1), a real minus, no thousands separator. */
function writeNumber(n: number, places: number): string {
  const text = Math.abs(n).toFixed(Math.max(places, placesOf(n)))
  return n < 0 && /[1-9]/.test(text) ? `${MINUS}${text}` : text
}

/** "Weight" becomes "weight" inside "Increase weight"; "VAT rate" keeps its capitals. */
function inSentence(label: string): string {
  return /^[A-Z]{2}/.test(label) ? label : label.charAt(0).toLowerCase() + label.slice(1)
}

export type NumberFieldProps = Omit<FieldTexts, 'label'> &
  Omit<
    React.InputHTMLAttributes<HTMLInputElement>,
    'type' | 'value' | 'defaultValue' | 'onChange' | 'size' | 'min' | 'max' | 'step' | 'inputMode' | 'role' | 'children'
  > & {
    /** The field's name. The step buttons are named from it ("Increase weight"). */
    label: string
    /** The number, or null for "no answer yet" (the box then shows `placeholder`). */
    value: number | null
    /** Gets the number on every change: typed (a comma is the decimal point), stepped or emptied (null). */
    onValueChange?: (value: number | null) => void
    /** The lowest value the buttons and arrow keys reach. A typed number is reported as typed. */
    min?: number
    max?: number
    /** What one press adds. 1 by default; its decimals are the decimals the box shows (0.1 shows "76.0"). */
    step?: number
    /** Where the first step starts while the value is null: with 7 and a step of 0.5 the first plus gives 7.5. */
    startAt?: number
    /** Quiet text inside the box after the number: "kg", "min". */
    unit?: string
    /** `lg` draws 48px step buttons everywhere, for the gym. */
    size?: 'md' | 'lg'
    /** The minus button's name; "Decrease <label>" by default. */
    decreaseLabel?: string
    /** The plus button's name; "Increase <label>" by default. */
    increaseLabel?: string
    /** An amount: in Present mode the box shows a mask until it has focus, and the number is not in the page. */
    private?: boolean
    /** For editing in place: Enter, or focus leaving the field, hands over the number. */
    onCommit?: (value: number | null) => void
    /** For editing in place: Esc. A cancelled edit is not committed when focus then leaves. */
    onCancel?: () => void
  }

/**
 * A number with a minus and a plus button on its sides, typed or stepped: weights, sets, portions,
 * hours, days. The value is a text box (`role="spinbutton"`), never `type="number"`, so a comma works and
 * a scroll wheel changes nothing; arrow keys step and holding a button repeats. An amount of money with no
 * steps is a `Field` with an `Input inputMode="decimal"`; a choice of a few fixed values is a `ChipGroup`.
 */
export const NumberField = React.forwardRef<HTMLInputElement, NumberFieldProps>(function NumberField(
  { label, hint, error, optional, labelHidden, id, className, ...props },
  ref,
) {
  return (
    <Field label={label} hint={hint} error={error} optional={optional} labelHidden={labelHidden} id={id} className={className}>
      <NumberBox ref={ref} label={label} {...props} />
    </Field>
  )
})

type NumberBoxProps = Omit<NumberFieldProps, 'hint' | 'error' | 'optional' | 'labelHidden' | 'id' | 'className'>

const NumberBox = React.forwardRef<HTMLInputElement, NumberBoxProps>(function NumberBox(
  {
    label,
    value,
    onValueChange,
    min,
    max,
    step = 1,
    startAt,
    unit,
    size = 'md',
    decreaseLabel,
    increaseLabel,
    private: isPrivate,
    onCommit,
    onCancel,
    disabled,
    readOnly,
    placeholder,
    style,
    onFocus,
    onBlur,
    onKeyDown,
    ...props
  },
  ref,
) {
  const field = useField()
  const calm = useCalm()
  const present = usePresentMode()
  const rootRef = React.useRef<HTMLDivElement | null>(null)
  const places = placesOf(step)
  const show = (n: number | null): string => (n === null ? '' : writeNumber(n, places))

  // The box holds what the person typed ("12,5", "abc"); a new value from outside replaces it.
  const [text, setText] = React.useState(() => show(value))
  const [seen, setSeen] = React.useState(value)
  if (!Object.is(seen, value)) {
    setSeen(value)
    if (!Object.is(readNumber(text), value)) setText(show(value))
  }
  const [focused, setFocused] = React.useState(false)
  const masked = Boolean(isPrivate) && present.on && !focused && text !== ''
  const locked = Boolean(disabled || readOnly)

  // After Enter has committed or Esc has cancelled, the blur that follows hands nothing over.
  const quiet = React.useRef(false)
  const hold = React.useRef<{ timer?: number; at: number | null; repeated: boolean }>({ at: null, repeated: false })
  React.useEffect(() => {
    const pressing = hold.current
    return () => window.clearTimeout(pressing.timer)
  }, [])

  const clamp = (n: number) => Math.min(max ?? Infinity, Math.max(min ?? -Infinity, n))
  const next = (from: number | null, dir: 1 | -1): number => {
    const base = from ?? startAt
    // No value and no `startAt`: the first press lands on the lowest allowed value (or 0).
    if (base === undefined || base === null) return clamp(0)
    return clamp(Number((base + dir * step).toFixed(Math.max(places, placesOf(base)))))
  }
  const report = (n: number | null) => {
    quiet.current = false
    if (!Object.is(n, value)) onValueChange?.(n)
  }
  const commit = () => {
    const n = readNumber(text)
    if (n !== null) setText(show(n))
    onCommit?.(n)
  }
  const stopHold = () => window.clearTimeout(hold.current.timer)

  const stepButton = (dir: 1 | -1) => {
    const atEnd = value !== null && (dir < 0 ? min !== undefined && value <= min : max !== undefined && value >= max)
    return (
      <IconButton
        icon={dir < 0 ? 'minus' : 'plus'}
        label={(dir < 0 ? decreaseLabel : increaseLabel) ?? `${dir < 0 ? 'Decrease' : 'Increase'} ${inSentence(label)}`}
        variant="secondary"
        tooltip={false}
        // The arrow keys step from the box, so the buttons are for pointers and screen readers, not one more tab stop each.
        tabIndex={-1}
        aria-controls={field?.id}
        disabled={locked || atEnd}
        className={cn('touch-manipulation', size === 'lg' && 'size-12')}
        // A press keeps focus where it is: in the box while typing, nowhere on a phone (no keyboard pops up).
        onMouseDown={(e) => e.preventDefault()}
        onPointerDown={(e) => {
          if (e.button > 0) return
          e.preventDefault()
          stopHold()
          hold.current.at = value
          hold.current.repeated = false
          const repeat = (delay: number) => {
            hold.current.timer = window.setTimeout(() => {
              const from = hold.current.at
              const to = next(from, dir)
              if (Object.is(to, from)) {
                hold.current.repeated = false // at the end the button turns off and no click follows
                return
              }
              hold.current.at = to
              hold.current.repeated = true
              quiet.current = false
              onValueChange?.(to)
              repeat(REPEAT_EVERY)
            }, delay)
          }
          repeat(REPEAT_AFTER)
        }}
        onPointerUp={stopHold}
        onPointerLeave={stopHold}
        onPointerCancel={stopHold}
        onContextMenu={(e) => e.preventDefault()}
        onClick={() => {
          // A press that repeated has done its steps; the click at its end adds none.
          if (hold.current.repeated) {
            hold.current.repeated = false
            return
          }
          report(next(value, dir))
        }}
      />
    )
  }

  const lg = size === 'lg'
  const textSize = lg ? 'text-heading touch:text-heading' : 'text-body touch:text-field'
  const samples = [min, max, startAt].filter((n): n is number => n !== undefined).map((n) => writeNumber(n, places).length)
  const chars = Math.max(4, ...samples, placeholder?.length ?? 0)
  const unitSpace = unit ? `calc(${unit.length + 1}ch + 0.75rem)` : undefined

  return (
    <div ref={rootRef} className="flex items-center gap-1.5 self-start">
      {stepButton(-1)}
      <span className="relative inline-flex">
        <input
          ref={ref}
          type="text"
          role="spinbutton"
          inputMode={Number.isInteger(step) ? 'numeric' : 'decimal'}
          autoComplete="off"
          // While masked the box holds nothing, so the number is not in the page (it comes back on focus).
          value={masked ? '' : text}
          placeholder={placeholder}
          disabled={disabled}
          readOnly={readOnly}
          aria-valuenow={!masked && value !== null ? value : undefined}
          aria-valuetext={!masked && value !== null && unit ? `${show(value)} ${unit}` : undefined}
          aria-valuemin={min}
          aria-valuemax={max}
          data-masked={masked ? '' : undefined}
          className={cn(
            inputBox(calm),
            'tabular-nums',
            unit ? 'text-right' : 'text-center',
            lg && 'h-12',
            textSize,
            masked && 'text-transparent caret-transparent placeholder:text-transparent',
          )}
          style={{ width: `calc(${chars + (unit ? unit.length + 1 : 0)}ch + 1.5rem + 2px)`, paddingRight: unitSpace, ...style }}
          {...props}
          {...fieldProps(field, props)}
          onChange={(e) => {
            setText(e.target.value)
            report(readNumber(e.target.value))
          }}
          onFocus={(e) => {
            setFocused(true)
            quiet.current = false
            onFocus?.(e)
          }}
          onBlur={(e) => {
            setFocused(false)
            onBlur?.(e)
            if (e.relatedTarget instanceof Node && rootRef.current?.contains(e.relatedTarget)) return
            if (quiet.current) {
              quiet.current = false
              const n = readNumber(text)
              if (n !== null) setText(show(n))
              return
            }
            commit()
          }}
          onKeyDown={(e) => {
            onKeyDown?.(e)
            if (e.defaultPrevented) return
            if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
              e.preventDefault()
              if (!locked) report(next(value, e.key === 'ArrowUp' ? 1 : -1))
            } else if (e.key === 'Enter' && onCommit) {
              e.preventDefault()
              commit()
              quiet.current = true
            } else if (e.key === 'Escape' && onCancel) {
              e.preventDefault()
              e.stopPropagation()
              quiet.current = true
              onCancel()
            }
          }}
        />
        {unit ? (
          <span
            aria-hidden="true"
            className={cn('pointer-events-none absolute inset-y-0 right-3 flex items-center text-body text-fg-3 touch:text-field', disabled && 'opacity-50')}
          >
            {unit}
          </span>
        ) : null}
        {masked ? (
          <span
            aria-hidden="true"
            className={cn('pointer-events-none absolute inset-y-0 left-3 flex items-center text-fg-3', unit ? 'justify-end' : 'right-3 justify-center', textSize)}
            style={unitSpace ? { right: unitSpace } : undefined}
          >
            <Mask />
          </span>
        ) : null}
      </span>
      {stepButton(1)}
    </div>
  )
})

/* ---------- Scale ---------- */

export type ScaleProps = FieldTexts & {
  /** The chosen number, or null for no answer yet. */
  value: number | null
  onValueChange: (value: number | null) => void
  /** The first box. 1 by default. */
  min?: number
  /** The last box. 5 by default; ten boxes become two rows of five on a phone. */
  max?: number
  /** The words under the first box; the word of `labels` for it by default. */
  lowLabel?: string
  /** The words under the last box; the word of `labels` for it by default. */
  highLabel?: string
  /**
   * Words for the answers, for all of them from `min` on (`['Rough', 'Poor', 'OK', 'Good', 'Great']`) or
   * for some (`{ 1: 'very easy', 7: 'very hard' }`). A box is named with the word as it is written
   * ("7 of 10, very hard"), and the chosen word shows under the row.
   */
  labels?: readonly string[] | Readonly<Partial<Record<number, string>>>
  /** A second tap on the chosen box clears it, for an optional answer. */
  clearable?: boolean
  disabled?: boolean
  /** Attributes for each box: `(n) => ({ 'data-testid': `energy-${n}` })`. */
  optionProps?: (value: number) => Hooks
  className?: string
} & Hooks

/**
 * A rating: a radiogroup of numbered boxes in one row (5 or 10), end words under the first and last.
 * The arrow keys move and pick. Answers that are words, not a range, are a `ChipGroup type="single"`
 * or a `RadioGroup`.
 */
export const Scale = React.forwardRef<HTMLDivElement, ScaleProps>(function Scale(
  { label, hint, error, optional, labelHidden, id, className, ...props },
  ref,
) {
  return (
    <Field label={label} hint={hint} error={error} optional={optional} labelHidden={labelHidden} id={id} className={className}>
      <ScaleRow ref={ref} {...props} />
    </Field>
  )
})

const isList = (labels: ScaleProps['labels']): labels is readonly string[] => Array.isArray(labels)

const ScaleRow = React.forwardRef<HTMLDivElement, Omit<ScaleProps, keyof FieldTexts | 'id' | 'className'>>(function ScaleRow(
  { value, onValueChange, min = 1, max = 5, lowLabel, highLabel, labels, clearable, disabled, optionProps, ...hooks },
  ref,
) {
  const field = useField()
  const calm = useCalm()
  const local = React.useRef<HTMLDivElement | null>(null)
  const numbers = Array.from({ length: Math.max(0, max - min + 1) }, (_, i) => min + i)
  const wordOf = (n: number): string | undefined => (isList(labels) ? labels[n - min] : labels?.[n])
  const tabStop = value !== null && numbers.includes(value) ? value : min
  const invalid = Boolean(field?.invalid)
  const low = lowLabel ?? wordOf(min)
  const high = highLabel ?? wordOf(max)
  const chosenWord = value !== null ? wordOf(value) : undefined
  // One row; more than seven boxes take two rows on a phone, so each stays 44 wide.
  const grid = { '--scale-cols': String(numbers.length), '--scale-phone-cols': String(numbers.length > 7 ? Math.ceil(numbers.length / 2) : numbers.length) } as React.CSSProperties

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const boxes = [...(local.current?.querySelectorAll<HTMLButtonElement>('[role="radio"]:not(:disabled)') ?? [])]
    const at = boxes.indexOf(e.target as HTMLButtonElement)
    if (at < 0) return
    const last = boxes.length - 1
    const to = { ArrowRight: at + 1, ArrowDown: at + 1, ArrowLeft: at - 1, ArrowUp: at - 1, Home: 0, End: last }[e.key]
    if (to === undefined) return
    e.preventDefault()
    const box = boxes[(to + boxes.length) % boxes.length]
    box?.focus()
    if (box?.dataset.value !== undefined) onValueChange(Number(box.dataset.value))
  }

  return (
    <>
      <div
        ref={(node) => assignRefs(node, local, ref)}
        role="radiogroup"
        aria-disabled={disabled || undefined}
        {...hooks}
        {...fieldProps(field, hooks)}
        aria-labelledby={hooks['aria-labelledby'] ?? field?.labelId}
        onKeyDown={onKeyDown}
        style={grid}
        className="grid grid-cols-[repeat(var(--scale-phone-cols),minmax(0,1fr))] gap-2 md:grid-cols-[repeat(var(--scale-cols),minmax(0,1fr))]"
      >
        {numbers.map((n) => {
          const on = value === n
          const word = wordOf(n)
          return (
            <button
              key={n}
              {...optionProps?.(n)}
              type="button"
              role="radio"
              aria-checked={on}
              aria-label={word ? `${n} of ${max}, ${word}` : `${n} of ${max}`}
              data-value={String(n)}
              tabIndex={n === tabStop ? 0 : -1}
              disabled={disabled}
              onClick={() => onValueChange(clearable && on ? null : n)}
              className={cn(
                'inline-flex h-(--control-h) min-w-(--control-h) cursor-pointer items-center justify-center rounded-lg border text-body font-medium tabular-nums select-none',
                'transition-colors disabled:cursor-default disabled:opacity-50',
                // Chosen: the accent fill and its ink; the fill itself is the mark, the name says "checked".
                on
                  ? 'border-accent bg-accent text-accent-fg hover:border-accent-hover hover:bg-accent-hover'
                  : cn('border-line-strong bg-surface text-fg hover:bg-surface-2 active:bg-press disabled:hover:bg-surface', invalid && (calm ? 'border-warn' : 'border-out')),
                focusRing,
              )}
            >
              {n}
            </button>
          )
        })}
      </div>
      {low || high || chosenWord ? (
        <div className="grid grid-cols-[1fr_auto_1fr] items-start gap-3">
          <span className="text-micro text-fg-3">{low}</span>
          <span className="text-center text-meta font-medium text-fg">{chosenWord}</span>
          <span className="text-right text-micro text-fg-3">{high}</span>
        </div>
      ) : null}
    </>
  )
})

/* ---------- DateField, TimeField ---------- */

type DateTimeProps = FieldTexts &
  Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type' | 'value' | 'defaultValue' | 'onChange' | 'children'> & {
    /** Hands over the input's own value: "" when it is emptied. */
    onValueChange?: (value: string) => void
  }

export type DateFieldProps = DateTimeProps & {
  /** A calendar day, `YYYY-MM-DD`; "" or null for none. */
  value: string | null
}

export type TimeFieldProps = DateTimeProps & {
  /** A time of day, `HH:MM` (24-hour); "" or null for none. */
  value: string | null
}

/** "Wednesday 2 December 2026", or "" for a value that is not a calendar day. */
function dateWords(value: string | null): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return ''
  const day = formatDate(value, 'weekday')
  return day ? `${day} ${value.slice(0, 4)}` : ''
}

/**
 * A calendar day: the browser's own date input in the `Input` box, so a phone shows its native picker.
 * The browser may draw the day as 12/02/2026, so the field writes it in words under itself, and a
 * module's own `hint` follows on the same line. A month or a period is the `PeriodBar`.
 */
export const DateField = React.forwardRef<HTMLInputElement, DateFieldProps>(function DateField(
  { label, hint, error, optional, labelHidden, id, className, ...props },
  ref,
) {
  const words = dateWords(props.value)
  const line = words ? (
    <>
      <span className="text-fg-2">{words}</span>
      {hint ? <>. {hint}</> : null}
    </>
  ) : (
    hint
  )
  return (
    <Field label={label} hint={line} error={error} optional={optional} labelHidden={labelHidden} id={id} className={className}>
      <DateTimeBox ref={ref} type="date" {...props} />
    </Field>
  )
})

/** A time of day: the browser's own time input in the `Input` box, so a phone shows its native picker. */
export const TimeField = React.forwardRef<HTMLInputElement, TimeFieldProps>(function TimeField(
  { label, hint, error, optional, labelHidden, id, className, ...props },
  ref,
) {
  return (
    <Field label={label} hint={hint} error={error} optional={optional} labelHidden={labelHidden} id={id} className={className}>
      <DateTimeBox ref={ref} type="time" {...props} />
    </Field>
  )
})

/**
 * Chromium makes the picker icon inside a date or time input a tab stop of its own, rings it in the
 * browser's black, and does not count it as the input's `:focus-visible`. The icon cannot be styled
 * while it has focus, so it draws no ring of its own and the whole box wears the Hub's ring instead.
 */
const pickerRing = cn(
  focusRing,
  'focus-within:border-accent focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ring',
  '[&::-webkit-calendar-picker-indicator]:rounded-sm [&::-webkit-calendar-picker-indicator]:outline-none',
)

const DateTimeBox = React.forwardRef<
  HTMLInputElement,
  Omit<DateTimeProps, keyof FieldTexts | 'id' | 'className'> & { type: 'date' | 'time'; value: string | null }
>(function DateTimeBox({ type, value, onValueChange, ...props }, ref) {
  const field = useField()
  const calm = useCalm()
  return (
    <input
      ref={ref}
      type={type}
      value={value ?? ''}
      onChange={(e) => onValueChange?.(e.target.value)}
      // iOS centres the value of a date input; the kit's boxes keep text on the left.
      className={cn(inputBox(calm), 'min-w-0 tabular-nums [&::-webkit-date-and-time-value]:text-left', pickerRing)}
      {...props}
      {...fieldProps(field, props)}
    />
  )
})

/* ---------- FileField ---------- */

type FileInputProps = React.InputHTMLAttributes<HTMLInputElement> & { [key: `data-${string}`]: string | undefined }

/** "812 bytes", "4.2 KB", "340 KB", "1.2 MB" (1 KB is 1,024 bytes, as the modules' size limits count). */
function fileSize(bytes: number): string {
  if (bytes < 1024) return bytes === 1 ? '1 byte' : `${bytes} bytes`
  const kb = bytes / 1024
  if (kb < 1024) return `${formatNumber(kb, { digits: kb < 10 ? 1 : 0 })} KB`
  const mb = kb / 1024
  return `${formatNumber(mb, { digits: mb < 10 ? 1 : 0 })} MB`
}

export type FileFieldProps = FieldTexts & {
  /** What the picker offers: ".csv", "image/jpeg,image/png". A dropped file is handed over as it is: check it in `onFiles`. */
  accept?: string
  /** Takes several files at once. */
  multiple?: boolean
  disabled?: boolean
  /** Gets the picked or dropped files (one, unless `multiple`). It only picks: sending is a separate button. */
  onFiles: (files: File[]) => void
  /** The "Remove" button after a pick. */
  onRemove?: () => void
  /** The files the field shows, when the module keeps them (to empty the field after a send). Left out, the field keeps them. */
  files?: readonly File[] | null
  /** An editor that saves every change uploads on pick: while this is on the field shows the progress, then "Remove". */
  busy?: boolean
  /** Attributes for the real `input type="file"` inside (a `data-testid`, so a test can set a file). */
  inputProps?: FileInputProps
  className?: string
} & Hooks

/**
 * A dashed drop area with a real file input named by the label: drop a file on it or choose one. It
 * only picks; sending is always a separate button, so a drop never submits. A button that sends the
 * file at once is a `FileButton`.
 */
export const FileField = React.forwardRef<HTMLInputElement, FileFieldProps>(function FileField(
  { label, hint, error, optional, labelHidden, id, className, ...props },
  ref,
) {
  return (
    <Field label={label} hint={hint} error={error} optional={optional} labelHidden={labelHidden} id={id} className={className}>
      <FileBox ref={ref} {...props} />
    </Field>
  )
})

const FileBox = React.forwardRef<HTMLInputElement, Omit<FileFieldProps, keyof FieldTexts | 'id' | 'className'>>(function FileBox(
  { accept, multiple, disabled, onFiles, onRemove, files, busy, inputProps, ...hooks },
  ref,
) {
  const field = useField()
  const calm = useCalm()
  const local = React.useRef<HTMLInputElement | null>(null)
  const [own, setOwn] = React.useState<readonly File[]>([])
  const [over, setOver] = React.useState(false)
  const shown = files === undefined ? own : (files ?? [])
  const off = Boolean(disabled || busy)
  const invalid = Boolean(field?.invalid)
  const nameId = React.useId()

  const take = (list: FileList | null | undefined) => {
    const picked = Array.from(list ?? [])
    const chosen = multiple ? picked : picked.slice(0, 1)
    if (!chosen.length) return
    if (files === undefined) setOwn(chosen)
    onFiles(chosen)
  }
  const remove = () => {
    if (files === undefined) setOwn([])
    onRemove?.()
    local.current?.focus() // the button goes away; focus stays in the field
  }
  const carriesFiles = (e: React.DragEvent) => !e.dataTransfer || Array.from(e.dataTransfer.types ?? []).includes('Files')
  const dragOver = (e: React.DragEvent) => {
    if (off || !carriesFiles(e)) return
    e.preventDefault()
    if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy'
    setOver(true)
  }

  return (
    <div
      // The whole area is the control's face: off, its words and its button look are switched off too.
      aria-disabled={disabled || undefined}
      {...hooks}
      aria-busy={busy || undefined}
      onDragEnter={dragOver}
      onDragOver={dragOver}
      onDragLeave={(e) => {
        if (!(e.relatedTarget instanceof Node && e.currentTarget.contains(e.relatedTarget))) setOver(false)
      }}
      onDrop={(e) => {
        e.preventDefault()
        setOver(false)
        if (!off) take(e.dataTransfer?.files)
      }}
      onClick={(e) => {
        // The whole area opens the picker; the input's own click and the Remove button do not.
        if (off || e.target === local.current || (e.target instanceof Element && e.target.closest('button'))) return
        local.current?.click()
      }}
      className={cn(
        'relative rounded-lg border border-dashed border-line-strong bg-surface transition-colors',
        !off && 'cursor-pointer hover:border-fg-3',
        invalid && (calm ? 'border-warn hover:border-warn' : 'border-out hover:border-out'),
        over && 'border-accent bg-accent-soft hover:border-accent',
        disabled && 'opacity-50',
        // The input is hidden from sight, so its keyboard focus rings the whole area.
        'has-[input:focus-visible]:outline-2 has-[input:focus-visible]:outline-offset-2 has-[input:focus-visible]:outline-ring',
      )}
    >
      <input
        ref={(node) => assignRefs(node, local, ref)}
        type="file"
        accept={accept}
        multiple={multiple}
        disabled={disabled}
        // Hidden from sight, never with `display: none`, so every phone browser opens the picker.
        className="sr-only"
        {...inputProps}
        {...fieldProps(field, inputProps ?? {})}
        onChange={(e) => {
          inputProps?.onChange?.(e)
          take(e.target.files)
          e.target.value = '' // the same file can be picked again
        }}
      />
      {shown.length ? (
        <div className="flex items-center gap-3 px-4 py-3">
          <span className="shrink-0 text-fg-3">
            <Icon name="file-text" />
          </span>
          <ul id={nameId} className="min-w-0 flex-1">
            {shown.map((file, i) => (
              <li key={`${file.name}-${i}`} className="flex min-w-0 items-baseline gap-2">
                <span className="min-w-0 truncate text-body font-medium text-fg">{file.name}</span>{' '}
                <span className="shrink-0 text-meta text-fg-3 tabular-nums">{fileSize(file.size)}</span>
              </li>
            ))}
          </ul>
          {busy ? (
            <span role="status" className="inline-flex shrink-0 items-center gap-2 text-meta text-fg-2">
              <Spinner size={16} />
              Uploading
            </span>
          ) : (
            <Button variant="secondary" size="sm" onClick={remove} disabled={disabled} aria-describedby={nameId}>
              Remove
            </Button>
          )}
        </div>
      ) : (
        <div className="flex min-h-28 flex-col items-center justify-center gap-2 px-4 py-5 text-center">
          <span className={cn(over ? 'text-accent' : 'text-fg-3')}>
            <Icon name="upload" />
          </span>
          <span className="text-body text-fg-2">{multiple ? 'Drop files here or choose them' : 'Drop a file here or choose one'}</span>
          {/* The look of a button; the real control is the input above, which the whole area opens. */}
          <Button asChild variant="secondary">
            <span aria-hidden="true">{multiple ? 'Choose files' : 'Choose file'}</span>
          </Button>
        </div>
      )}
    </div>
  )
})

/* ---------- OptionGroup, Option ---------- */

type OptionGroupState = {
  value: string | null | undefined
  tabStop: string | undefined
  disabled: boolean
  pick: (value: string) => void
}

const OptionGroupContext = React.createContext<OptionGroupState | null>(null)
/** Where an `Option` sits in its group: its number key is this plus one. */
const OptionIndexContext = React.createContext(-1)

/** The options of a group in order, also when a module hands them over in fragments or arrays. */
function optionsOf(children: React.ReactNode): React.ReactElement<Partial<OptionProps>>[] {
  return React.Children.toArray(children).flatMap((child) => {
    if (!React.isValidElement<{ children?: React.ReactNode }>(child)) return []
    if (child.type === React.Fragment) return optionsOf(child.props.children)
    return [child as React.ReactElement<Partial<OptionProps>>]
  })
}

export type OptionGroupProps = {
  /** Names the group for screen readers ("Your answer"). Not drawn. Inside a `Field` the field's label names it. */
  label?: string
  /** The chosen answer. */
  value: string | null | undefined
  onValueChange: (value: string) => void
  /**
   * The pane that shows the question. Number keys 1 to 9 pick an answer while focus is anywhere inside it,
   * and never in a field. Left out, they work while focus is inside the group.
   */
  keysWithin?: React.RefObject<HTMLElement | null>
  /** Enter on the chosen answer sends it, so it can be sent without leaving the group. */
  onSubmit?: (value: string) => void
  disabled?: boolean
  className?: string
  /** `Option`s. */
  children: React.ReactNode
} & Hooks

/**
 * The big answer buttons of a question step: a radiogroup of `Option`s, each with its number key, a title,
 * a one-line trade-off, an optional price and a "Recommended" badge. Keys 1 to 9 pick, the arrow keys
 * move, Enter on the chosen one calls `onSubmit`. Short answers in a form are a `RadioGroup` or a
 * `ChipGroup type="single"`.
 */
export const OptionGroup = React.forwardRef<HTMLDivElement, OptionGroupProps>(function OptionGroup(
  { label, value, onValueChange, keysWithin, onSubmit, disabled, className, children, ...hooks },
  ref,
) {
  const field = useField()
  const local = React.useRef<HTMLDivElement | null>(null)
  const items = optionsOf(children)
  const answers = items.map((item) => ({ value: item.props.value, disabled: Boolean(disabled || item.props.disabled) }))
  const usable = answers.filter((answer) => !answer.disabled)
  const tabStop = usable.some((answer) => answer.value === value) && value != null ? value : usable[0]?.value

  const focusAnswer = (answer: string) => {
    const radios = local.current?.querySelectorAll<HTMLElement>('[role="radio"]') ?? []
    for (const radio of radios) if (radio.dataset.value === answer) radio.focus()
  }
  const numberKey = (e: Pick<KeyboardEvent, 'key' | 'target' | 'ctrlKey' | 'metaKey' | 'altKey' | 'defaultPrevented' | 'preventDefault'>) => {
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || !/^[1-9]$/.test(e.key) || inField(e.target)) return
    const answer = answers[Number(e.key) - 1]
    if (!answer?.value || answer.disabled) return
    e.preventDefault()
    onValueChange(answer.value)
    focusAnswer(answer.value)
  }

  // The pane listens with the newest handler, without subscribing again on every render.
  const latest = React.useRef(numberKey)
  React.useLayoutEffect(() => {
    latest.current = numberKey
  })
  React.useEffect(() => {
    const pane = keysWithin?.current
    if (!pane) return
    const listen = (e: KeyboardEvent) => latest.current(e)
    pane.addEventListener('keydown', listen)
    return () => pane.removeEventListener('keydown', listen)
  }, [keysWithin])

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!keysWithin?.current?.contains(e.currentTarget)) numberKey(e)
    if (e.defaultPrevented) return
    const target = e.target as HTMLElement
    if (e.key === 'Enter' && onSubmit && value != null && target.getAttribute('role') === 'radio' && target.dataset.value === value) {
      e.preventDefault()
      onSubmit(value)
      return
    }
    const radios = [...(local.current?.querySelectorAll<HTMLElement>('[role="radio"]:not(:disabled)') ?? [])]
    const at = radios.indexOf(target)
    if (at < 0) return
    const to = { ArrowDown: at + 1, ArrowRight: at + 1, ArrowUp: at - 1, ArrowLeft: at - 1, Home: 0, End: radios.length - 1 }[e.key]
    if (to === undefined) return
    e.preventDefault()
    const radio = radios[(to + radios.length) % radios.length]
    radio?.focus()
    if (radio?.dataset.value !== undefined) onValueChange(radio.dataset.value)
  }

  const state: OptionGroupState = { value, tabStop, disabled: Boolean(disabled), pick: onValueChange }
  return (
    <div
      ref={(node) => assignRefs(node, local, ref)}
      role="radiogroup"
      aria-disabled={disabled || undefined}
      {...hooks}
      {...fieldProps(field, hooks)}
      aria-label={hooks['aria-label'] ?? label}
      aria-labelledby={hooks['aria-labelledby'] ?? (label ? undefined : field?.labelId)}
      onKeyDown={onKeyDown}
      className={cn('grid gap-2', className)}
    >
      <OptionGroupContext.Provider value={state}>
        {items.map((item, i) => (
          <OptionIndexContext.Provider key={item.props.value ?? i} value={i}>
            {item}
          </OptionIndexContext.Provider>
        ))}
      </OptionGroupContext.Provider>
    </div>
  )
})

export type OptionProps = {
  /** This answer's value in its `OptionGroup`. */
  value: string
  /** The answer in a few words: the option's name. */
  title: React.ReactNode
  /** The one-line trade-off under the title. */
  description?: React.ReactNode
  /** A price on the right ("€14"). */
  price?: React.ReactNode
  /** Marks the answer the agent or the Hub suggests with a "Recommended" badge. */
  recommended?: boolean
  disabled?: boolean
  className?: string
} & Hooks

/**
 * One answer of an `OptionGroup`. Chosen is the `accent-soft` fill with a 2px `accent` border (the thicker
 * border is the mark that is not colour) and its number key filled. Named by its title; the badge, the
 * trade-off and the price describe it.
 */
export const Option = React.forwardRef<HTMLButtonElement, OptionProps>(function Option(
  { value, title, description, price, recommended, disabled, className, ...hooks },
  ref,
) {
  const group = React.useContext(OptionGroupContext)
  const index = React.useContext(OptionIndexContext)
  const auto = React.useId()
  const ids = { title: `${auto}-title`, badge: `${auto}-badge`, description: `${auto}-description`, price: `${auto}-price` }
  const on = group?.value === value
  const off = Boolean(disabled || group?.disabled)
  const describedBy = [recommended && ids.badge, description && ids.description, price && ids.price, hooks['aria-describedby']].filter(Boolean).join(' ')
  return (
    <button
      ref={ref}
      type="button"
      {...hooks}
      role="radio"
      aria-checked={on}
      aria-labelledby={hooks['aria-labelledby'] ?? ids.title}
      aria-describedby={describedBy || undefined}
      data-value={value}
      tabIndex={group ? (group.tabStop === value ? 0 : -1) : undefined}
      disabled={off}
      onClick={() => group?.pick(value)}
      className={cn(
        'flex w-full cursor-pointer items-start gap-3 rounded-lg border border-line-strong bg-surface px-3.5 py-3 text-left text-body text-fg',
        'transition-colors hover:bg-hover active:bg-press disabled:cursor-default disabled:opacity-50 disabled:hover:bg-surface',
        // Chosen: one pixel more border, one less padding, so nothing inside moves.
        on && 'border-2 border-accent bg-accent-soft px-[calc(--spacing(3.5)-1px)] py-[calc(--spacing(3)-1px)] hover:bg-accent-soft active:bg-accent-soft',
        focusRing,
        className,
      )}
    >
      {index >= 0 && index < 9 ? (
        <span
          aria-hidden="true"
          className={cn(
            'mt-px inline-grid h-5.5 min-w-5.5 shrink-0 place-items-center rounded-sm border px-1 text-micro font-semibold tabular-nums',
            on ? 'border-accent bg-accent text-accent-fg' : 'border-line-strong bg-surface text-fg-2',
          )}
        >
          {index + 1}
        </span>
      ) : null}
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span id={ids.title} className="font-medium">
            {title}
          </span>
          {recommended ? (
            // On the chosen answer's accent-soft fill the badge would vanish: it takes the surface there.
            <Badge id={ids.badge} tone="accent" className={on ? 'bg-surface' : undefined}>
              Recommended
            </Badge>
          ) : null}
          {price ? (
            <span id={ids.price} className="ml-auto text-meta whitespace-nowrap text-fg-2 tabular-nums">
              {price}
            </span>
          ) : null}
        </span>
        {description ? (
          <span id={ids.description} className="mt-0.5 block text-meta text-fg-2">
            {description}
          </span>
        ) : null}
      </span>
    </button>
  )
})
