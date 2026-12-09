import * as React from 'react'
import { focusRing } from './actions'
import { cn } from './cn'
import { useCalm } from './context'
import { Icon } from './icons'

/*
 * The shell of a form field: the label above, the hint and the error under the control,
 * and the wiring between them. `Field` wraps an `Input`, `Textarea` or `Select`; the kit's self-labelled
 * fields (`NumberField`, `DateField`, `SearchField`, `CopyField` ...) use the same shell.
 */

/** What a control inside a `Field` needs to know. */
export type FieldWiring = {
  /** The id the label points at; the control takes it unless it has its own. */
  id: string
  /** The id of the label element, for a group that is named with `aria-labelledby`. */
  labelId: string
  /** The ids of the hint, the error and "Optional", joined, or undefined when there is none. */
  describedBy: string | undefined
  invalid: boolean
}

export const FieldContext = React.createContext<FieldWiring | null>(null)

/** Reads the wiring of the `Field` around a control, if there is one. */
export function useField(): FieldWiring | null {
  return React.useContext(FieldContext)
}

/** The props a control spreads to be named and described by its `Field`. Own props win. */
export function fieldProps(
  field: FieldWiring | null,
  own: { id?: string; 'aria-labelledby'?: string; 'aria-describedby'?: string; 'aria-invalid'?: React.AriaAttributes['aria-invalid'] },
): {
  id: string | undefined
  'aria-labelledby': string | undefined
  'aria-describedby': string | undefined
  'aria-invalid': React.AriaAttributes['aria-invalid']
} {
  // A control with its own id is not the one the label's `htmlFor` points at, so the label names it by id.
  const ownId = own.id !== undefined && field !== null && own.id !== field.id
  return {
    id: own.id ?? field?.id,
    'aria-labelledby': own['aria-labelledby'] ?? (ownId ? field.labelId : undefined),
    'aria-describedby': [own['aria-describedby'], field?.describedBy].filter(Boolean).join(' ') || undefined,
    'aria-invalid': own['aria-invalid'] ?? (field?.invalid ? true : undefined),
  }
}

/** The box every text control shares: 36 high (44 on touch), 8 radius, `surface`, a 1px `line-strong` border. */
export function inputBox(calm: boolean): string {
  return cn(
    'h-(--control-h) w-full rounded-lg border border-line-strong bg-surface px-3 text-body text-fg touch:text-field',
    'transition-colors placeholder:text-fg-3 hover:border-fg-3 focus-visible:border-accent',
    calm ? 'aria-invalid:border-warn' : 'aria-invalid:border-out',
    'disabled:opacity-50 disabled:hover:border-line-strong read-only:hover:border-line-strong',
    focusRing,
  )
}

/** A label for a control. Old code places it by hand; new code lets `Field` draw it. */
export function Label({ className, ...props }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn('text-meta font-medium text-fg', className)} {...props} />
}

/** The props every self-labelled field takes. */
export type FieldTexts = {
  /** The control's name: always visible unless `labelHidden`. */
  label: React.ReactNode
  /** One quiet line under the control. */
  hint?: React.ReactNode
  /** What is wrong and what to do. Read out when it appears. */
  error?: React.ReactNode
  /** Writes "Optional" beside the label. Required is the default and has no mark. */
  optional?: boolean
  /** Keeps the name for screen readers without drawing it (a table header or row title already says it). */
  labelHidden?: boolean
}

export type FieldProps = FieldTexts & {
  /** The control's id. Made up when left out. */
  id?: string
  className?: string
  children: React.ReactNode
}

/**
 * Names and describes the control inside it. It wires `htmlFor`, `aria-describedby` and `aria-invalid`,
 * so the control's name is the label alone and the hint, the error and "Optional" are its description.
 */
export function Field({ label, hint, error, optional, labelHidden, id, className, children }: FieldProps) {
  const auto = React.useId()
  const controlId = id ?? `${auto}-control`
  const calm = useCalm()
  const showError = error !== undefined && error !== null && error !== false && error !== ''
  const ids = {
    hint: `${auto}-hint`,
    error: `${auto}-error`,
    optional: `${auto}-optional`,
  }
  const describedBy = [optional ? ids.optional : null, hint ? ids.hint : null, showError ? ids.error : null].filter(Boolean).join(' ')
  const wiring: FieldWiring = {
    id: controlId,
    labelId: `${auto}-label`,
    describedBy: describedBy || undefined,
    invalid: showError,
  }
  return (
    <div data-field="" className={cn('flex min-w-0 flex-col gap-1.5', className)}>
      <div className={cn('flex items-baseline gap-2', labelHidden && 'sr-only')}>
        <Label id={wiring.labelId} htmlFor={controlId}>
          {label}
        </Label>
        {optional ? (
          <span id={ids.optional} className="text-meta text-fg-3">
            Optional
          </span>
        ) : null}
      </div>
      <FieldContext.Provider value={wiring}>{children}</FieldContext.Provider>
      {hint ? (
        <p id={ids.hint} className="text-meta text-fg-3">
          {hint}
        </p>
      ) : null}
      {showError ? (
        <p id={ids.error} role="alert" className={cn('flex items-start gap-1.5 text-meta', calm ? 'text-warn-ink' : 'text-out-ink')}>
          <span className="mt-px shrink-0">
            <Icon name={calm ? 'triangle-exclamation-point' : 'circle-exclamation-point'} size={16} />
          </span>
          <span>{error}</span>
        </p>
      ) : null}
    </div>
  )
}
