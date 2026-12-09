// What every Contrarian dialog shares: the kit's `Dialog` (a bottom sheet on a phone)
// with a `<form>` inside, the fields as kit `Field`s, a failed save as a `Notice tone="out"` above
// the actions (what was typed stays), and the actions bottom right: Cancel first, the submit last,
// Back on the left of a dialog with steps. The kit moves focus in, traps it and gives it back to
// what opened the dialog (a menu item's menu button included).
import { Button, Dialog, DialogActions, DialogClose, DialogContent, Notice, isApiError, type ApiError } from '@homehub/sdk'
import { useState, type ReactNode, type RefObject } from 'react'

export function FormDialog({
  open,
  onOpenChange,
  title,
  description,
  step,
  size = 'md',
  children,
  actions,
  back,
  error,
  onSubmit,
  testId,
  role,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Verb and object: "Record a sale: NORD". */
  title: string
  description?: ReactNode
  /** "Step 2 of 2" beside the title of a dialog with steps. */
  step?: string
  size?: 'sm' | 'md' | 'lg'
  children: ReactNode
  /** The buttons: Cancel first, the submit last. */
  actions: ReactNode
  /** Back, on the left of the actions, for a dialog with steps. */
  back?: ReactNode
  /** A failed save, in words: a `Notice` above the actions. */
  error?: string | null
  onSubmit?: () => void
  testId?: string
  /** `alertdialog` for a confirm before something that cannot be undone. */
  role?: 'dialog' | 'alertdialog'
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* `role` only when set: an explicit undefined would take Radix's role="dialog" away. */}
      <DialogContent title={title} description={description} step={step} size={size} data-testid={testId} {...(role ? { role } : null)}>
        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault()
            onSubmit?.()
          }}
        >
          <div className="flex flex-col gap-4">{children}</div>
          {error ? (
            <div className="mt-4">
              <Notice tone="out">{error}</Notice>
            </div>
          ) : null}
          <DialogActions back={back}>{actions}</DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The submit of a dialog: the one primary. It keeps its size and words while saving and ignores presses. */
export function SaveButton({ saving, children, testId, variant = 'primary' }: { saving: boolean; children: ReactNode; testId?: string; variant?: 'primary' | 'danger' }) {
  return (
    <Button type="submit" variant={variant} loading={saving} data-testid={testId}>
      {children}
    </Button>
  )
}

/** Cancel: closes the dialog and keeps nothing. */
export function CancelButton({ children = 'Cancel' }: { children?: ReactNode }) {
  return (
    <DialogClose asChild>
      <Button type="button" variant="secondary">
        {children}
      </Button>
    </DialogClose>
  )
}

/**
 * After a refused save: focus goes to the first field with an error, and for a group of
 * radios to its chosen radio or its first one (a `radiogroup` itself takes no focus). Call it with
 * the form's container after the errors are set; it waits a frame so the `aria-invalid` is in the page.
 */
export function focusFirstError(root: RefObject<HTMLElement | null> | HTMLElement | null) {
  requestAnimationFrame(() => {
    const el = root && 'current' in root ? root.current : root
    const hit = (el ?? document).querySelector<HTMLElement>('[aria-invalid="true"]')
    if (!hit) return
    const target = hit.getAttribute('role') === 'radiogroup' ? (hit.querySelector<HTMLElement>('input:checked') ?? hit.querySelector<HTMLElement>('input:not(:disabled)')) : hit
    target?.focus()
  })
}

/**
 * A number that changes each time the dialog opens (and when its subject changes while open). The
 * dialogs key their form by it, so a new opening starts from the props with nothing left from the
 * last one, while a closing dialog stays mounted and gives focus back.
 */
export function useOpenKey(open: boolean, subject?: unknown): number {
  const [seen, setSeen] = useState({ open, subject })
  const [key, setKey] = useState(0)
  if (seen.open !== open || (open && seen.subject !== subject)) {
    setSeen({ open, subject })
    if (open) setKey((k) => k + 1)
  }
  return key
}

/** A number typed by the owner: "1,234.5" and "1234,5" both read; empty or invalid is null. */
export function parseNumber(text: string): number | null {
  const t = text.trim().replace(/\s/g, '')
  if (!t) return null
  const normal = /^\d{1,3}(,\d{3})+(\.\d+)?$/.test(t) ? t.replace(/,/g, '') : t.replace(',', '.')
  const n = Number(normal)
  return Number.isFinite(n) ? n : null
}

type Problem = { loc?: unknown[]; msg?: unknown }

function problems(error: ApiError): Problem[] {
  return Array.isArray(error.detail) ? (error.detail as Problem[]).filter((d) => d && typeof d === 'object') : []
}

/**
 * What a failed save says: the API's own sentence (a 409 names the conflict, a 422 the field),
 * else a plain one. What was typed stays in the form.
 */
export function saveError(error: ApiError | null | undefined): string | null {
  if (!error) return null
  if (isApiError(error)) {
    // a server fault (5xx) never shows its own text: it is not written for the owner
    if (error.status >= 500) return "Couldn't save. Nothing was changed. Try again."
    if (typeof error.detail === 'string' && error.detail) {
      return error.status === 409 && /version/i.test(error.detail) ? 'This changed meanwhile. Close the dialog and open it again.' : error.detail
    }
    const first = problems(error)[0]
    if (first && typeof first.msg === 'string') return first.msg.replace(/^Value error, /, '')
    if (error.status === 0) return "Couldn't reach the Hub. Nothing was saved. Check the connection and try again."
  }
  return "Couldn't save. Nothing was changed. Try again."
}

/** The error of one field from a 422 answer (its `loc` ends with the field name), if any. */
export function fieldError(error: ApiError | null | undefined, field: string): string | null {
  if (!error || !isApiError(error) || error.status !== 422) return null
  const hit = problems(error).find((d) => Array.isArray(d.loc) && d.loc.at(-1) === field)
  return hit && typeof hit.msg === 'string' ? hit.msg.replace(/^Value error, /, '') : null
}
