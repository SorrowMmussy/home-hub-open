// Small parts the company sections share: the confirm before a step the API cannot take back and two
// word rules for backend phrases.
import { Button, Dialog, DialogActions, DialogClose, DialogContent } from '@homehub/sdk'
import type { ReactNode } from 'react'

/** "Risk discount" as "risk discount" inside a sentence; an acronym at the start ("ADR ratio") stays. */
export function lowerFirst(text: string): string {
  return /^[A-Z][A-Z]/.test(text) ? text : text.charAt(0).toLowerCase() + text.slice(1)
}

/** The first letter in capitals and a full stop at the end: a backend phrase as a sentence. */
export function sentence(text: string): string {
  const t = text.trim()
  if (!t) return ''
  const head = t.charAt(0).toUpperCase() + t.slice(1)
  return /[.!?]$/.test(head) ? head : `${head}.`
}

/**
 * A confirm before a step that cannot be put back: `Dialog size="sm"`, announced as an
 * alert with what happens, Cancel first (it gets the focus) and the danger button last.
 */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirm,
  onConfirm,
  testId,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description: ReactNode
  confirm: string
  onConfirm: () => void
  testId?: string
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="sm" role="alertdialog" title={title} description={description} data-testid={testId}>
        <DialogActions>
          <DialogClose asChild>
            <Button variant="secondary">Cancel</Button>
          </DialogClose>
          <Button
            variant="danger"
            onClick={() => {
              onConfirm()
              onOpenChange(false)
            }}
          >
            {confirm}
          </Button>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}
